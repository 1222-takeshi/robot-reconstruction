import Foundation

/// A tightly packed (no row padding) single-plane image.
struct PackedPlane: Equatable {
    let width: Int
    let height: Int
    let data: Data
}

/// Everything needed to write one frame; produced off the ARSession thread.
struct EncodedFrame {
    let sampleIndex: Int
    let arTimestamp: Double
    let rgbJPEG: Data
    let rgbWidth: Int
    let rgbHeight: Int
    let depthRaw: PackedPlane
    let confidenceRaw: PackedPlane
    let depthSmoothed: PackedPlane
    let confidenceSmoothed: PackedPlane?
    let cameraTransform: [[Float]]
    let cameraIntrinsics: [[Float]]
    let tracking: TrackingRecord
}

enum PackageError: Error, LocalizedError, Equatable {
    case invalidPlane(String)
    case unsafePath(String)
    case validationFailed(String)

    var errorDescription: String? {
        switch self {
        case .invalidPlane(let detail): return "invalid plane: \(detail)"
        case .unsafePath(let path): return "unsafe package path: \(path)"
        case .validationFailed(let detail): return "package validation failed: \(detail)"
        }
    }
}

/// Writes one `<session-id>.rrcapture/` directory. Not thread-safe: call from
/// a single serial queue (the BoundedWorkQueue worker, then finalize).
final class PackageWriter {
    let root: URL
    private let framesHandle: FileHandle
    private let encoder = CaptureSchema.makeEncoder()
    private(set) var records: [FrameRecord] = []

    init(parentDirectory: URL, sessionID: UUID) throws {
        root = parentDirectory.appendingPathComponent(
            PackageLayout.packageName(sessionID: sessionID), isDirectory: true)
        let fm = FileManager.default
        guard !fm.fileExists(atPath: root.path) else {
            throw PackageError.validationFailed("package already exists")
        }
        try fm.createDirectory(at: root, withIntermediateDirectories: true)
        for stream in PackageLayout.Stream.allCases {
            try fm.createDirectory(
                at: root.appendingPathComponent(stream.rawValue, isDirectory: true),
                withIntermediateDirectories: false)
        }
        let framesURL = root.appendingPathComponent(PackageLayout.framesFile)
        guard fm.createFile(atPath: framesURL.path, contents: nil) else {
            throw CocoaError(.fileWriteUnknown)
        }
        framesHandle = try FileHandle(forWritingTo: framesURL)
    }

    deinit {
        try? framesHandle.close()
    }

    /// Write the frame's blobs, then append its frames.jsonl line.
    /// frame_index is the number of frames already written (contiguous from 0).
    @discardableResult
    func write(_ frame: EncodedFrame) throws -> FrameRecord {
        let index = records.count
        let rgb = try writeBlob(
            frame.rgbJPEG, stream: .rgb, index: index, width: frame.rgbWidth, height: frame.rgbHeight)
        let depthRaw = try writePlane(frame.depthRaw, stream: .depthRaw, index: index)
        let confidenceRaw = try writePlane(frame.confidenceRaw, stream: .confidenceRaw, index: index)
        let depthSmoothed = try writePlane(frame.depthSmoothed, stream: .depthSmoothed, index: index)
        let confidenceSmoothed = try frame.confidenceSmoothed.map {
            try writePlane($0, stream: .confidenceSmoothed, index: index)
        }
        let record = FrameRecord(
            frameIndex: index,
            sampleIndex: frame.sampleIndex,
            arTimestamp: frame.arTimestamp,
            rgb: rgb,
            depthRaw: depthRaw,
            confidenceRaw: confidenceRaw,
            depthSmoothed: depthSmoothed,
            confidenceSmoothed: confidenceSmoothed,
            cameraTransform: frame.cameraTransform,
            cameraIntrinsics: frame.cameraIntrinsics,
            tracking: frame.tracking
        )
        var line = try encoder.encode(record)
        line.append(0x0A)
        try framesHandle.write(contentsOf: line)
        records.append(record)
        return record
    }

    private func writePlane(_ plane: PackedPlane, stream: PackageLayout.Stream, index: Int) throws -> BlobRecord {
        guard let bytes = stream.bytesPerElement, plane.width > 0, plane.height > 0,
            plane.data.count == plane.width * plane.height * bytes
        else {
            throw PackageError.invalidPlane(
                "\(stream.rawValue) \(plane.width)x\(plane.height) \(plane.data.count)B")
        }
        return try writeBlob(plane.data, stream: stream, index: index, width: plane.width, height: plane.height)
    }

    private func writeBlob(
        _ data: Data, stream: PackageLayout.Stream, index: Int, width: Int, height: Int
    ) throws -> BlobRecord {
        let relative = PackageLayout.relativePath(stream, frameIndex: index)
        try data.write(to: try resolve(relative), options: .atomic)
        return BlobRecord(path: relative, width: width, height: height, sha256: Digest.sha256Hex(data))
    }

    private func resolve(_ relative: String) throws -> URL {
        guard PackageLayout.isSafeRelativePath(relative) else { throw PackageError.unsafePath(relative) }
        return root.appendingPathComponent(relative)
    }

    /// Write session.json and checksums.sha256, then re-validate the package on
    /// disk. Returns the package digest: SHA-256 of checksums.sha256.
    func finalize(manifest: SessionManifest) throws -> String {
        try framesHandle.synchronize()
        let session = try CaptureSchema.makeEncoder(pretty: true).encode(manifest)
        try session.write(to: try resolve(PackageLayout.sessionFile), options: .atomic)
        let checksumsData = Data(try checksumListing().utf8)
        try checksumsData.write(to: try resolve(PackageLayout.checksumsFile), options: .atomic)
        try validate(manifest: manifest)
        return Digest.sha256Hex(checksumsData)
    }

    /// `<sha256>  <relative path>` lines sorted by path, excluding the listing itself.
    func checksumListing() throws -> String {
        try packageFiles()
            .filter { $0 != PackageLayout.checksumsFile }
            .map { "\(try Digest.sha256Hex(fileAt: try resolve($0)))  \($0)\n" }
            .joined()
    }

    /// Relative paths of all regular files, sorted bytewise.
    func packageFiles() throws -> [String] {
        let rootPath = root.standardizedFileURL.resolvingSymlinksInPath().path
        let keys: [URLResourceKey] = [.isRegularFileKey, .isSymbolicLinkKey]
        guard let enumerator = FileManager.default.enumerator(at: root, includingPropertiesForKeys: keys)
        else { throw PackageError.validationFailed("cannot enumerate package") }
        var paths: [String] = []
        for case let url as URL in enumerator {
            let values = try url.resourceValues(forKeys: Set(keys))
            if values.isSymbolicLink == true {
                throw PackageError.validationFailed("symlink \(url.lastPathComponent)")
            }
            guard values.isRegularFile == true else { continue }
            let full = url.standardizedFileURL.resolvingSymlinksInPath().path
            guard full.hasPrefix(rootPath + "/") else { throw PackageError.unsafePath(full) }
            let relative = String(full.dropFirst(rootPath.count + 1))
            guard PackageLayout.isSafeRelativePath(relative) else { throw PackageError.unsafePath(relative) }
            paths.append(relative)
        }
        return paths.sorted { Array($0.utf8).lexicographicallyPrecedes(Array($1.utf8)) }
    }

    /// Post-write check mirroring the offline verifier's structural rules.
    func validate(manifest: SessionManifest) throws {
        let counts = manifest.counts
        guard counts.savedFrames == records.count else {
            throw PackageError.validationFailed("saved_frames \(counts.savedFrames) != records \(records.count)")
        }
        let accounted =
            (records.map(\.sampleIndex) + counts.droppedSampleIndices + counts.skippedSampleIndices).sorted()
        guard accounted == Array(0..<counts.sampledFrames) else {
            throw PackageError.validationFailed("sample accounting does not partition sampled frames")
        }
        let framesText = try String(contentsOf: try resolve(PackageLayout.framesFile), encoding: .utf8)
        guard framesText.split(separator: "\n").count == records.count else {
            throw PackageError.validationFailed("frames.jsonl line count")
        }
        var previous = -Double.infinity
        for record in records {
            guard record.arTimestamp > previous else {
                throw PackageError.validationFailed("non-monotonic timestamp")
            }
            previous = record.arTimestamp
            let blobs: [(BlobRecord?, PackageLayout.Stream)] = [
                (record.rgb, .rgb), (record.depthRaw, .depthRaw), (record.confidenceRaw, .confidenceRaw),
                (record.depthSmoothed, .depthSmoothed), (record.confidenceSmoothed, .confidenceSmoothed),
            ]
            for case let (blob?, stream) in blobs {
                let attributes = try FileManager.default.attributesOfItem(atPath: try resolve(blob.path).path)
                let size = (attributes[.size] as? NSNumber)?.intValue
                if let bytes = stream.bytesPerElement, size != blob.width * blob.height * bytes {
                    throw PackageError.validationFailed("\(blob.path) size")
                }
            }
        }
        let listed = try String(contentsOf: try resolve(PackageLayout.checksumsFile), encoding: .utf8)
            .split(separator: "\n")
            .map { line -> String in
                let parts = line.components(separatedBy: "  ")
                return parts.count == 2 ? parts[1] : ""
            }
        guard listed == (try packageFiles().filter { $0 != PackageLayout.checksumsFile }) else {
            throw PackageError.validationFailed("checksums do not cover package")
        }
    }
}
