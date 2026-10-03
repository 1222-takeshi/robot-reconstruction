import Foundation

enum IngestOutcome: Equatable {
    case notSampled
    case skippedMissingDepth
    case dropped
    case enqueued
}

struct CaptureResult {
    let packageURL: URL
    let status: String
    let packageDigest: String?
    let counts: CaptureCounts
    let failure: String?
}

/// Sampling + bounded writer + explicit accounting for one recording.
///
/// Threading contract: `ingest` and `counts` are used from one serial queue
/// (the ARSession delegate queue). `finish` is called once, after the caller
/// has stopped calling `ingest`, from any queue other than the writer queue.
final class CaptureRecorder<Snapshot>: @unchecked Sendable {
    private(set) var counts = CaptureCounts()
    private var sampler: FrameSampler
    private var enqueuedSampleIndices: [Int] = []
    private let writer: PackageWriter
    private var queue: BoundedWorkQueue<(Int, Snapshot)>!
    private let failureLock = NSLock()
    private var failureMessage: String?

    init(
        writer: PackageWriter,
        savedFPS: Double = CaptureSchema.requestedSavedFPS,
        capacity: Int = CaptureSchema.writerQueueCapacity,
        encode: @escaping (Snapshot, Int) throws -> EncodedFrame
    ) {
        self.writer = writer
        self.sampler = FrameSampler(savedFPS: savedFPS)
        self.queue = BoundedWorkQueue(capacity: capacity, label: "rrcapture.writer") {
            [unowned self] job in
            let (sampleIndex, snapshot) = job
            guard self.failure == nil else { return }
            do {
                try writer.write(try encode(snapshot, sampleIndex))
            } catch {
                self.recordFailure("write failed at sample \(sampleIndex): \(error.localizedDescription)")
            }
        }
    }

    var failure: String? {
        failureLock.lock()
        defer { failureLock.unlock() }
        return failureMessage
    }

    var writerBacklog: Int { queue.pendingCount }

    func recordFailure(_ message: String) {
        failureLock.lock()
        if failureMessage == nil { failureMessage = message }
        failureLock.unlock()
    }

    /// Offer one ARFrame. `hasDepth` is checked before any copy; `snapshot`
    /// performs the copy and runs only when a writer slot was reserved, so a
    /// full queue costs no allocation.
    @discardableResult
    func ingest(timestamp: TimeInterval, hasDepth: Bool, snapshot: () throws -> Snapshot) -> IngestOutcome {
        counts.arFramesReceived += 1
        guard sampler.shouldSample(timestamp: timestamp) else { return .notSampled }
        let sampleIndex = counts.sampledFrames
        counts.sampledFrames += 1
        guard hasDepth else {
            counts.skippedSampleIndices.append(sampleIndex)
            return .skippedMissingDepth
        }
        guard failure == nil, queue.tryReserve() else {
            counts.droppedSampleIndices.append(sampleIndex)
            return .dropped
        }
        do {
            let copied = try snapshot()
            enqueuedSampleIndices.append(sampleIndex)
            queue.submit((sampleIndex, copied))
            return .enqueued
        } catch {
            queue.cancelReservation()
            counts.droppedSampleIndices.append(sampleIndex)
            recordFailure("frame copy failed at sample \(sampleIndex): \(error.localizedDescription)")
            return .dropped
        }
    }

    /// Drain the writer, reconcile accounting, and finalize the package.
    /// Enqueued samples that were not written (after a failure) become drops.
    func finish(makeManifest: (CaptureCounts, String, String?) -> SessionManifest) throws -> CaptureResult {
        queue.drain()
        var final = counts
        let written = writer.records.map(\.sampleIndex)
        let unwritten = Set(enqueuedSampleIndices).subtracting(written)
        final.droppedSampleIndices = (final.droppedSampleIndices + unwritten).sorted()
        final.savedFrames = written.count
        if written.isEmpty { recordFailure("no frames were saved") }
        let failure = self.failure
        let status = failure == nil ? "complete" : "incomplete"
        let manifest = makeManifest(final, status, failure)
        var digest: String?
        if status == "complete" {
            digest = try writer.finalize(manifest: manifest)
        } else {
            try writer.writeIncompleteManifest(manifest)
        }
        return CaptureResult(
            packageURL: writer.root, status: status, packageDigest: digest, counts: final, failure: failure)
    }
}

extension PackageWriter {
    /// Keep diagnostics for a failed capture; the verifier rejects status != complete.
    func writeIncompleteManifest(_ manifest: SessionManifest) throws {
        let data = try CaptureSchema.makeEncoder(pretty: true).encode(manifest)
        try data.write(to: root.appendingPathComponent(PackageLayout.sessionFile), options: .atomic)
    }
}
