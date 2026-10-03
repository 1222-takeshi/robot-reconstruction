import CryptoKit
import Foundation
import simd

/// simd matrices are column-major (`m[c]` is column c). Serialized form is
/// row-major nested arrays: `result[row][column] == m[column][row]`. This is a
/// storage-layout conversion only; the mathematical matrix is unchanged.
enum MatrixSerialization {
    static func rowMajor(_ m: simd_float4x4) -> [[Float]] {
        (0..<4).map { row in (0..<4).map { column in m[column][row] } }
    }

    static func rowMajor(_ m: simd_float3x3) -> [[Float]] {
        (0..<3).map { row in (0..<3).map { column in m[column][row] } }
    }
}

/// Fixed-rate sampling on ARFrame.timestamp: the first frame of each
/// 1/fps slot (slots counted from the first frame seen) is sampled.
struct FrameSampler {
    let interval: TimeInterval
    private var origin: TimeInterval?
    private var lastSlot: Int64 = -1

    init(savedFPS: Double) {
        precondition(savedFPS > 0 && savedFPS.isFinite)
        interval = 1.0 / savedFPS
    }

    mutating func shouldSample(timestamp: TimeInterval) -> Bool {
        guard timestamp.isFinite else { return false }
        let start = origin ?? timestamp
        origin = start
        guard timestamp >= start else { return false }
        // Small epsilon keeps exact slot boundaries (e.g. 0.2 s) in the new slot.
        let slot = Int64(((timestamp - start) / interval + 1e-6).rounded(.down))
        guard slot > lastSlot else { return false }
        lastSlot = slot
        return true
    }
}

/// Serial background worker with a hard cap on jobs in flight.
/// `tryReserve` never blocks the caller; a refused reservation is a drop that
/// the caller must account for.
final class BoundedWorkQueue<Job>: @unchecked Sendable {
    let capacity: Int
    private let lock = NSLock()
    private var inFlight = 0
    private let queue: DispatchQueue
    private let group = DispatchGroup()
    private let process: (Job) -> Void

    init(capacity: Int, label: String, process: @escaping (Job) -> Void) {
        precondition(capacity > 0)
        self.capacity = capacity
        self.queue = DispatchQueue(label: label, qos: .userInitiated)
        self.process = process
    }

    var pendingCount: Int {
        lock.lock()
        defer { lock.unlock() }
        return inFlight
    }

    /// Reserve one slot. Returns false (and reserves nothing) when full.
    func tryReserve() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard inFlight < capacity else { return false }
        inFlight += 1
        return true
    }

    /// Give back a reservation that will not be submitted.
    func cancelReservation() {
        lock.lock()
        inFlight -= 1
        lock.unlock()
    }

    /// Submit a job for a previously successful reservation.
    func submit(_ job: Job) {
        group.enter()
        queue.async { [self] in
            process(job)
            lock.lock()
            inFlight -= 1
            lock.unlock()
            group.leave()
        }
    }

    /// Block until every submitted job finished. Never call on the worker queue.
    func drain() {
        group.wait()
    }
}

enum PackageLayout {
    static let sessionFile = "session.json"
    static let framesFile = "frames.jsonl"
    static let checksumsFile = "checksums.sha256"

    enum Stream: String, CaseIterable {
        case rgb
        case depthRaw = "depth_raw"
        case depthSmoothed = "depth_smoothed"
        case confidenceRaw = "confidence_raw"
        case confidenceSmoothed = "confidence_smoothed"

        var fileExtension: String {
            switch self {
            case .rgb: return "jpg"
            case .depthRaw, .depthSmoothed: return "f32"
            case .confidenceRaw, .confidenceSmoothed: return "u8"
            }
        }

        /// Bytes per pixel for raw binary streams; nil for JPEG.
        var bytesPerElement: Int? {
            switch self {
            case .rgb: return nil
            case .depthRaw, .depthSmoothed: return 4
            case .confidenceRaw, .confidenceSmoothed: return 1
            }
        }
    }

    static func packageName(sessionID: UUID) -> String {
        "\(sessionID.uuidString.lowercased()).\(CaptureSchema.packageExtension)"
    }

    /// Deterministic `<stream>/<frame_index zero-padded to 6>.<ext>`.
    static func relativePath(_ stream: Stream, frameIndex: Int) -> String {
        precondition(frameIndex >= 0 && frameIndex <= 999_999)
        let digits = String(frameIndex)
        let padded = String(repeating: "0", count: max(0, 6 - digits.count)) + digits
        return "\(stream.rawValue)/\(padded).\(stream.fileExtension)"
    }

    /// Same rule as scripts/verify_rrcapture.py: relative POSIX path made of
    /// [A-Za-z0-9_.-] components, no empty/./.. components, no backslash.
    static func isSafeRelativePath(_ path: String) -> Bool {
        guard !path.isEmpty, !path.hasPrefix("/"), !path.contains("\\") else { return false }
        let allowed = Set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")
        for component in path.split(separator: "/", omittingEmptySubsequences: false) {
            if component.isEmpty || component == "." || component == ".." { return false }
            if !component.allSatisfy({ allowed.contains($0) }) { return false }
        }
        return true
    }
}

enum Digest {
    static func sha256Hex(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    static func sha256Hex(fileAt url: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var hasher = SHA256()
        while let chunk = try handle.read(upToCount: 1 << 20), !chunk.isEmpty {
            hasher.update(data: chunk)
        }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }
}
