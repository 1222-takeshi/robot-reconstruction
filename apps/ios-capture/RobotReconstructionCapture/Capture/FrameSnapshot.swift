import ARKit
import CoreImage
import CoreVideo

enum SnapshotError: Error, LocalizedError {
    case missingDepth
    case unexpectedPixelFormat(String, OSType)
    case pixelBufferCopyFailed(String)
    case jpegEncodingFailed

    var errorDescription: String? {
        switch self {
        case .missingDepth: return "ARFrame lacks sceneDepth/smoothedSceneDepth"
        case .unexpectedPixelFormat(let name, let format): return "\(name): unexpected pixel format \(format)"
        case .pixelBufferCopyFailed(let detail): return "pixel buffer copy failed: \(detail)"
        case .jpegEncodingFailed: return "JPEG encoding failed"
        }
    }
}

/// Data copied out of an ARFrame on the ARSession delegate queue so that the
/// ARFrame itself is released immediately (ARKit stalls if frames are retained).
struct FrameSnapshot {
    let arTimestamp: TimeInterval
    let image: CVPixelBuffer  // deep copy of capturedImage (YCbCr 4:2:0)
    let depthRaw: PackedPlane
    let confidenceRaw: PackedPlane
    let depthSmoothed: PackedPlane
    let confidenceSmoothed: PackedPlane?
    let transform: simd_float4x4
    let intrinsics: simd_float3x3
    let tracking: TrackingRecord

    /// Cheap check performed before any copy.
    static func hasRequiredDepth(_ frame: ARFrame) -> Bool {
        frame.sceneDepth?.confidenceMap != nil && frame.smoothedSceneDepth != nil
    }

    init(frame: ARFrame) throws {
        guard let raw = frame.sceneDepth, let rawConfidence = raw.confidenceMap,
            let smoothed = frame.smoothedSceneDepth
        else { throw SnapshotError.missingDepth }
        arTimestamp = frame.timestamp
        image = try PixelBufferCopy.deepCopy(frame.capturedImage)
        depthRaw = try PixelBufferCopy.packedPlane(
            raw.depthMap, name: "sceneDepth", format: kCVPixelFormatType_DepthFloat32, bytesPerElement: 4)
        confidenceRaw = try PixelBufferCopy.packedPlane(
            rawConfidence, name: "sceneDepth.confidence", format: kCVPixelFormatType_OneComponent8,
            bytesPerElement: 1)
        depthSmoothed = try PixelBufferCopy.packedPlane(
            smoothed.depthMap, name: "smoothedSceneDepth", format: kCVPixelFormatType_DepthFloat32,
            bytesPerElement: 4)
        confidenceSmoothed = try smoothed.confidenceMap.map {
            try PixelBufferCopy.packedPlane(
                $0, name: "smoothedSceneDepth.confidence", format: kCVPixelFormatType_OneComponent8,
                bytesPerElement: 1)
        }
        transform = frame.camera.transform
        intrinsics = frame.camera.intrinsics
        tracking = TrackingRecord(camera: frame.camera, mapping: frame.worldMappingStatus)
    }

    /// Runs on the writer queue: JPEG-encode and convert to the package record.
    /// The CIImage carries no metadata, so the JPEG has no EXIF location.
    func encoded(sampleIndex: Int, context: CIContext) throws -> EncodedFrame {
        let options = [
            kCGImageDestinationLossyCompressionQuality as CIImageRepresentationOption: CaptureSchema.jpegQuality
        ]
        guard let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
            let jpeg = context.jpegRepresentation(
                of: CIImage(cvPixelBuffer: image), colorSpace: colorSpace, options: options)
        else { throw SnapshotError.jpegEncodingFailed }
        return EncodedFrame(
            sampleIndex: sampleIndex,
            arTimestamp: arTimestamp,
            rgbJPEG: jpeg,
            rgbWidth: CVPixelBufferGetWidth(image),
            rgbHeight: CVPixelBufferGetHeight(image),
            depthRaw: depthRaw,
            confidenceRaw: confidenceRaw,
            depthSmoothed: depthSmoothed,
            confidenceSmoothed: confidenceSmoothed,
            cameraTransform: MatrixSerialization.rowMajor(transform),
            cameraIntrinsics: MatrixSerialization.rowMajor(intrinsics),
            tracking: tracking)
    }
}

extension TrackingRecord {
    init(camera: ARCamera, mapping: ARFrame.WorldMappingStatus) {
        let state: String
        var reason: String?
        switch camera.trackingState {
        case .normal:
            state = "normal"
        case .notAvailable:
            state = "not_available"
        case .limited(let limitedReason):
            state = "limited"
            switch limitedReason {
            case .initializing: reason = "initializing"
            case .excessiveMotion: reason = "excessive_motion"
            case .insufficientFeatures: reason = "insufficient_features"
            case .relocalizing: reason = "relocalizing"
            @unknown default: reason = "unknown"
            }
        }
        let status: String
        switch mapping {
        case .notAvailable: status = "not_available"
        case .limited: status = "limited"
        case .extending: status = "extending"
        case .mapped: status = "mapped"
        @unknown default: status = "unknown"
        }
        self.init(state: state, reason: reason, worldMappingStatus: status)
    }
}

enum PixelBufferCopy {
    /// Copy a single-plane buffer into tightly packed rows (drops row padding).
    static func packedPlane(
        _ buffer: CVPixelBuffer, name: String, format: OSType, bytesPerElement: Int
    ) throws -> PackedPlane {
        let actual = CVPixelBufferGetPixelFormatType(buffer)
        guard actual == format, !CVPixelBufferIsPlanar(buffer) else {
            throw SnapshotError.unexpectedPixelFormat(name, actual)
        }
        CVPixelBufferLockBaseAddress(buffer, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(buffer, .readOnly) }
        let width = CVPixelBufferGetWidth(buffer)
        let height = CVPixelBufferGetHeight(buffer)
        let rowBytes = width * bytesPerElement
        let stride = CVPixelBufferGetBytesPerRow(buffer)
        guard let base = CVPixelBufferGetBaseAddress(buffer), stride >= rowBytes else {
            throw SnapshotError.pixelBufferCopyFailed(name)
        }
        var data = Data(count: rowBytes * height)
        data.withUnsafeMutableBytes { destination in
            for row in 0..<height {
                memcpy(destination.baseAddress! + row * rowBytes, base + row * stride, rowBytes)
            }
        }
        // Apple silicon iOS devices are little-endian: native Float32 bytes are LE.
        return PackedPlane(width: width, height: height, data: data)
    }

    /// Deep copy (all planes + attachments) so the ARFrame can be released.
    static func deepCopy(_ source: CVPixelBuffer) throws -> CVPixelBuffer {
        let width = CVPixelBufferGetWidth(source)
        let height = CVPixelBufferGetHeight(source)
        let format = CVPixelBufferGetPixelFormatType(source)
        var copy: CVPixelBuffer?
        let attributes = [kCVPixelBufferIOSurfacePropertiesKey as String: [String: Any]()] as CFDictionary
        let status = CVPixelBufferCreate(nil, width, height, format, attributes, &copy)
        guard status == kCVReturnSuccess, let destination = copy else {
            throw SnapshotError.pixelBufferCopyFailed("CVPixelBufferCreate \(status)")
        }
        CVBufferPropagateAttachments(source, destination)
        CVPixelBufferLockBaseAddress(source, .readOnly)
        CVPixelBufferLockBaseAddress(destination, [])
        defer {
            CVPixelBufferUnlockBaseAddress(destination, [])
            CVPixelBufferUnlockBaseAddress(source, .readOnly)
        }
        if CVPixelBufferIsPlanar(source) {
            for plane in 0..<CVPixelBufferGetPlaneCount(source) {
                try copyRows(
                    from: CVPixelBufferGetBaseAddressOfPlane(source, plane),
                    sourceStride: CVPixelBufferGetBytesPerRowOfPlane(source, plane),
                    to: CVPixelBufferGetBaseAddressOfPlane(destination, plane),
                    destinationStride: CVPixelBufferGetBytesPerRowOfPlane(destination, plane),
                    rows: CVPixelBufferGetHeightOfPlane(source, plane))
            }
        } else {
            try copyRows(
                from: CVPixelBufferGetBaseAddress(source), sourceStride: CVPixelBufferGetBytesPerRow(source),
                to: CVPixelBufferGetBaseAddress(destination),
                destinationStride: CVPixelBufferGetBytesPerRow(destination), rows: height)
        }
        return destination
    }

    private static func copyRows(
        from source: UnsafeMutableRawPointer?, sourceStride: Int,
        to destination: UnsafeMutableRawPointer?, destinationStride: Int, rows: Int
    ) throws {
        guard let source, let destination else { throw SnapshotError.pixelBufferCopyFailed("nil base address") }
        let bytes = min(sourceStride, destinationStride)
        for row in 0..<rows {
            memcpy(destination + row * destinationStride, source + row * sourceStride, bytes)
        }
    }
}
