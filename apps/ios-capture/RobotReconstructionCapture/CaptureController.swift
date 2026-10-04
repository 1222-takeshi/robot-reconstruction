import ARKit
import CoreImage
import SwiftUI
import UIKit

/// Owns the single ARSession. All recorder state is confined to `queue`,
/// which is also the ARSession delegate queue.
final class ARCaptureDriver: NSObject, ARSessionDelegate, @unchecked Sendable {
    struct Status {
        let counts: CaptureCounts
        let backlog: Int
        let tracking: TrackingRecord
        let recording: Bool
    }

    /// Delivered on the main queue when the session itself fails (e.g. camera denied).
    var onSessionFailure: ((String) -> Void)?
    /// Delivered on the main queue when the session is interrupted; frames resuming re-enable Start.
    var onInterruption: (() -> Void)?

    static let requiredSemantics: ARConfiguration.FrameSemantics = [.sceneDepth, .smoothedSceneDepth]

    static var isSupported: Bool {
        ARWorldTrackingConfiguration.isSupported
            && ARWorldTrackingConfiguration.supportsFrameSemantics(requiredSemantics)
    }

    let session = ARSession()
    private(set) var configuration: ARWorldTrackingConfiguration?
    private let queue = DispatchQueue(label: "rrcapture.arsession", qos: .userInteractive)
    private let ciContext = CIContext(options: [.cacheIntermediates: false])
    private var recorder: CaptureRecorder<FrameSnapshot>?
    private var interruptions = 0
    /// False once the session is interrupted/failed: no further frame enters the recorder.
    private var acceptingFrames = true
    private var forcedStopPosted = false
    private var lastStatusTime: TimeInterval = 0
    private var lastTracking: TrackingRecord?

    /// Delivered on the main queue.
    var onStatus: ((Status) -> Void)?
    /// Delivered on the main queue when recording must stop (interruption/failure).
    var onForcedStop: ((String) -> Void)?

    override init() {
        super.init()
        session.delegate = self
        session.delegateQueue = queue
    }

    /// Run the one world-tracking session. Called once; never re-run or reset.
    func runOnce() {
        guard configuration == nil, Self.isSupported else { return }
        let configuration = ARWorldTrackingConfiguration()
        configuration.frameSemantics = Self.requiredSemantics
        configuration.worldAlignment = .gravity
        session.run(configuration)
        self.configuration = configuration
    }

    func startRecording(writer: PackageWriter) {
        queue.async { [self] in
            interruptions = 0
            acceptingFrames = true
            forcedStopPosted = false
            let context = ciContext
            recorder = CaptureRecorder(writer: writer) { snapshot, sampleIndex in
                try snapshot.encoded(sampleIndex: sampleIndex, context: context)
            }
        }
    }

    /// Detach the recorder on the delegate queue (no further ingest), then hand
    /// it to `finish` on a background queue for draining and finalization.
    func stopRecording(finish: @escaping (CaptureRecorder<FrameSnapshot>?, Int) -> Void) {
        queue.async { [self] in
            let detached = recorder
            recorder = nil
            let count = interruptions
            DispatchQueue.global(qos: .userInitiated).async { finish(detached, count) }
        }
    }

    // MARK: ARSessionDelegate (on `queue`)

    func session(_ session: ARSession, didUpdate frame: ARFrame) {
        let tracking = TrackingRecord(camera: frame.camera, mapping: frame.worldMappingStatus)
        if let recorder, acceptingFrames {
            recorder.ingest(timestamp: frame.timestamp, hasDepth: FrameSnapshot.hasRequiredDepth(frame)) {
                try FrameSnapshot(frame: frame)
            }
            if let failure = recorder.failure {
                postForcedStop(failure)
            }
        }
        // Throttle UI updates to ~5 Hz, but always report tracking changes.
        guard frame.timestamp - lastStatusTime >= 0.2 || tracking != lastTracking else { return }
        lastStatusTime = frame.timestamp
        lastTracking = tracking
        let status = Status(
            counts: recorder?.counts ?? CaptureCounts(), backlog: recorder?.writerBacklog ?? 0,
            tracking: tracking, recording: recorder != nil)
        DispatchQueue.main.async { [weak self] in self?.onStatus?(status) }
    }

    func sessionWasInterrupted(_ session: ARSession) {
        DispatchQueue.main.async { [weak self] in self?.onInterruption?() }
        guard recorder != nil else { return }
        interruptions += 1
        acceptingFrames = false
        postForcedStop("ARSession was interrupted; recording stopped to keep one continuous world frame")
    }

    func session(_ session: ARSession, didFailWithError error: Error) {
        let message = error.localizedDescription
        DispatchQueue.main.async { [weak self] in self?.onSessionFailure?(message) }
        guard let recorder else { return }
        acceptingFrames = false
        recorder.recordFailure("ARSession failed: \(error.localizedDescription)")
        postForcedStop("ARSession failed: \(error.localizedDescription)")
    }

    private func postForcedStop(_ message: String) {
        guard !forcedStopPosted else { return }
        forcedStopPosted = true
        DispatchQueue.main.async { [weak self] in self?.onForcedStop?(message) }
    }
}

@MainActor
final class CaptureController: ObservableObject {
    enum Phase: Equatable {
        case unsupported
        case idle
        case recording
        case finalizing
        case completed(CompletedCapture)
        case failed(String)
    }

    struct CompletedCapture: Equatable {
        let url: URL
        let digest: String
        let savedFrames: Int
        let droppedFrames: Int
        let skippedFrames: Int
        let note: String?
    }

    /// Refuse to start below this free space (a 60 s capture is roughly 0.5-1 GB).
    static let minimumFreeBytes: Int64 = 2_000_000_000

    @Published private(set) var phase: Phase
    @Published private(set) var queuedFrames = 0
    @Published private(set) var droppedFrames = 0
    @Published private(set) var skippedFrames = 0
    @Published private(set) var writerBacklog = 0
    @Published private(set) var trackingText = "starting"
    @Published private(set) var trackingNormal = false
    @Published private(set) var elapsed: TimeInterval = 0
    @Published private(set) var freeSpaceText = ""
    @Published private(set) var hint: String?

    let driver = ARCaptureDriver()
    var session: ARSession { driver.session }
    let lidarSupported = ARCaptureDriver.isSupported

    private var startDate: Date?
    private var sessionID = UUID()
    private var timer: Timer?
    private var lastDropped = 0
    private var dropHintUntil = Date.distantPast
    private var forcedStopNote: String?
    /// Start stays disabled until the session actually delivers frames.
    @Published private(set) var sessionRunning = false
    @Published private(set) var sessionError: String?

    init() {
        phase = ARCaptureDriver.isSupported ? .idle : .unsupported
        driver.onStatus = { [weak self] status in self?.apply(status) }
        driver.onForcedStop = { [weak self] message in self?.forceStop(message) }
        driver.onSessionFailure = { [weak self] message in
            self?.sessionRunning = false
            self?.sessionError = "ARSession failed: \(message). Restart the app to capture again."
        }
        driver.onInterruption = { [weak self] in self?.sessionRunning = false }
    }

    func onAppear() {
        refreshFreeSpace()
        driver.runOnce()
    }

    var canStart: Bool {
        switch phase {
        case .idle, .completed, .failed: return lidarSupported && sessionRunning && sessionError == nil
        default: return false
        }
    }

    func start() {
        guard canStart else { return }
        refreshFreeSpace()
        do {
            let directory = try Self.capturesDirectory()
            if let free = Self.freeBytes(at: directory), free < Self.minimumFreeBytes {
                phase = .failed("Not enough free storage (need ≥ 2 GB)")
                return
            }
            sessionID = UUID()
            let writer = try PackageWriter(parentDirectory: directory, sessionID: sessionID)
            startDate = Date()
            forcedStopNote = nil
            queuedFrames = 0
            droppedFrames = 0
            skippedFrames = 0
            lastDropped = 0
            elapsed = 0
            phase = .recording
            driver.startRecording(writer: writer)
            timer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in
                Task { @MainActor in self?.tick() }
            }
        } catch {
            phase = .failed("Cannot create capture package: \(error.localizedDescription)")
        }
    }

    func stop() {
        guard phase == .recording else { return }
        timer?.invalidate()
        timer = nil
        phase = .finalizing
        let endDate = Date()
        let context = ManifestContext(
            sessionID: sessionID, start: startDate ?? endDate, end: endDate,
            configuration: driver.configuration)
        // Finalization hashes the whole package; keep running if the app is backgrounded.
        let backgroundTask = UIApplication.shared.beginBackgroundTask(withName: "rrcapture.finalize")
        driver.stopRecording { [weak self] recorder, interruptions in
            let outcome = Self.finalize(recorder, context: context, interruptions: interruptions)
            Task { @MainActor [weak self] in
                defer { UIApplication.shared.endBackgroundTask(backgroundTask) }
                guard let self else { return }
                if case .completed(let capture) = outcome {
                    self.phase = .completed(capture.with(note: self.forcedStopNote))
                } else {
                    self.phase = outcome
                }
                self.refreshFreeSpace()
            }
        }
    }

    /// Runs off the main thread: drain the writer and write session/checksums.
    nonisolated private static func finalize(
        _ recorder: CaptureRecorder<FrameSnapshot>?, context: ManifestContext, interruptions: Int
    ) -> Phase {
        guard let recorder else { return .failed("No active recorder") }
        do {
            let result = try recorder.finish { counts, status, failure in
                context.manifest(counts: counts, status: status, failure: failure, interruptions: interruptions)
            }
            guard let digest = result.packageDigest, result.status == "complete" else {
                return .failed("Capture incomplete: \(result.failure ?? "unknown error")")
            }
            return .completed(
                CompletedCapture(
                    url: result.packageURL, digest: digest, savedFrames: result.counts.savedFrames,
                    droppedFrames: result.counts.droppedSampledFrames,
                    skippedFrames: result.counts.skippedMissingDepth, note: nil))
        } catch {
            return .failed("Finalize failed: \(error.localizedDescription)")
        }
    }

    private func forceStop(_ message: String) {
        guard phase == .recording else { return }
        forcedStopNote = message
        stop()
    }

    private func tick() {
        if let startDate { elapsed = Date().timeIntervalSince(startDate) }
    }

    private func apply(_ status: ARCaptureDriver.Status) {
        sessionRunning = true
        trackingNormal = status.tracking.state == "normal"
        trackingText = [status.tracking.state, status.tracking.reason].compactMap { $0 }.joined(separator: ": ")
        guard phase == .recording, status.recording else {
            hint = trackingNormal ? nil : "Tracking \(trackingText) — move slowly over textured surfaces"
            return
        }
        let counts = status.counts
        queuedFrames = counts.sampledFrames - counts.droppedSampledFrames - counts.skippedMissingDepth
        skippedFrames = counts.skippedMissingDepth
        writerBacklog = status.backlog
        if counts.droppedSampledFrames > lastDropped {
            dropHintUntil = Date().addingTimeInterval(2)
        }
        lastDropped = counts.droppedSampledFrames
        droppedFrames = lastDropped
        if Date() < dropHintUntil {
            hint = "Writer is falling behind — move more slowly"
        } else if !trackingNormal {
            hint = "Tracking \(trackingText) — move slowly over textured surfaces"
        } else {
            hint = nil
        }
    }

    private func refreshFreeSpace() {
        guard let directory = try? Self.capturesDirectory(), let free = Self.freeBytes(at: directory) else {
            freeSpaceText = "free space unknown"
            return
        }
        freeSpaceText = ByteCountFormatter.string(fromByteCount: free, countStyle: .file) + " free"
    }

    nonisolated static func capturesDirectory() throws -> URL {
        let documents = try FileManager.default.url(
            for: .documentDirectory, in: .userDomainMask, appropriateFor: nil, create: true)
        var directory = documents.appendingPathComponent("Captures", isDirectory: true)
        try FileManager.default.createDirectory(
            at: directory, withIntermediateDirectories: true,
            attributes: [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication])
        // Camera imagery must not leave the device through iCloud/Finder backups.
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try directory.setResourceValues(values)
        return directory
    }

    nonisolated static func freeBytes(at url: URL) -> Int64? {
        try? url.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
            .volumeAvailableCapacityForImportantUsage
    }
}

extension CaptureController.CompletedCapture {
    func with(note: String?) -> Self {
        Self(
            url: url, digest: digest, savedFrames: savedFrames, droppedFrames: droppedFrames,
            skippedFrames: skippedFrames, note: note)
    }
}

/// Values gathered on the main actor at Stop and used off-main to build session.json.
struct ManifestContext: Sendable {
    let sessionID: UUID
    let start: Date
    let end: Date
    let videoWidth: Int
    let videoHeight: Int
    let videoFPS: Int
    let autoFocus: Bool
    let systemName: String
    let systemVersion: String

    @MainActor
    init(sessionID: UUID, start: Date, end: Date, configuration: ARWorldTrackingConfiguration?) {
        self.sessionID = sessionID
        self.start = start
        self.end = end
        let format = configuration?.videoFormat
        videoWidth = Int(format?.imageResolution.width ?? 0)
        videoHeight = Int(format?.imageResolution.height ?? 0)
        videoFPS = format?.framesPerSecond ?? 0
        autoFocus = configuration?.isAutoFocusEnabled ?? false
        systemName = UIDevice.current.systemName
        systemVersion = UIDevice.current.systemVersion
    }

    func manifest(counts: CaptureCounts, status: String, failure: String?, interruptions: Int) -> SessionManifest {
        let iso = ISO8601DateFormatter()
        iso.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let info = Bundle.main.infoDictionary
        return SessionManifest(
            sessionId: sessionID.uuidString.lowercased(),
            status: status,
            captureStartedAtUtc: iso.string(from: start),
            captureEndedAtUtc: iso.string(from: end),
            app: .init(
                bundleVersion: info?["CFBundleShortVersionString"] as? String ?? "unknown",
                build: info?["CFBundleVersion"] as? String ?? "unknown"),
            device: .init(modelIdentifier: Self.modelIdentifier(), systemName: systemName, systemVersion: systemVersion),
            arkit: .init(
                frameSemantics: ["sceneDepth", "smoothedSceneDepth"],
                supportsSceneDepth: ARWorldTrackingConfiguration.supportsFrameSemantics(.sceneDepth),
                supportsSmoothedSceneDepth: ARWorldTrackingConfiguration.supportsFrameSemantics(.smoothedSceneDepth),
                worldAlignment: "gravity",
                autoFocusEnabled: autoFocus,
                videoFormat: .init(imageWidth: videoWidth, imageHeight: videoHeight, framesPerSecond: videoFPS),
                runCallsDuringRecording: 0,
                interruptionsDuringRecording: interruptions),
            sampling: .init(
                requestedSavedFps: CaptureSchema.requestedSavedFPS, policy: SessionManifest.samplingPolicy,
                writerQueueCapacity: CaptureSchema.writerQueueCapacity),
            counts: counts,
            formats: SessionManifest.formatDescription,
            coordinateConvention: SessionManifest.coordinateConventionDescription,
            privacy: .init(statement: SessionManifest.privacyStatement),
            failureReason: failure)
    }

    /// Hardware model identifier such as "iPhone16,1" (not a unique device ID).
    static func modelIdentifier() -> String {
        var info = utsname()
        uname(&info)
        return withUnsafeBytes(of: &info.machine) { bytes in
            String(decoding: bytes.prefix { $0 != 0 }, as: UTF8.self)
        }
    }
}
