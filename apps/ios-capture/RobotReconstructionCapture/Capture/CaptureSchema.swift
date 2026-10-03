import Foundation

/// robot-reconstruction-capture-v1 constants and records.
/// Normative description: docs/iphone-capture.md; offline check: scripts/verify_rrcapture.py.
enum CaptureSchema {
    static let version = "robot-reconstruction-capture-v1"
    static let packageExtension = "rrcapture"
    /// Precommitted MVP sampling rate. Not tuned from scan quality.
    static let requestedSavedFPS: Double = 5
    /// Maximum sampled frames copied but not yet written (bounds RAM).
    static let writerQueueCapacity = 8
    static let jpegQuality: Double = 0.9

    /// snake_case keys, sorted, no escaped slashes: byte-stable output.
    static func makeEncoder(pretty: Bool = false) -> JSONEncoder {
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        encoder.outputFormatting = pretty
            ? [.sortedKeys, .withoutEscapingSlashes, .prettyPrinted]
            : [.sortedKeys, .withoutEscapingSlashes]
        return encoder
    }
}

struct BlobRecord: Codable, Equatable {
    let path: String
    let width: Int
    let height: Int
    let sha256: String
}

struct TrackingRecord: Encodable, Equatable {
    /// normal | limited | not_available
    let state: String
    /// initializing | excessive_motion | insufficient_features | relocalizing | unknown | nil
    let reason: String?
    /// not_available | limited | extending | mapped | unknown
    let worldMappingStatus: String

    private enum CodingKeys: String, CodingKey {
        case state, reason, worldMappingStatus
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(state, forKey: .state)
        try container.encode(reason, forKey: .reason)  // explicit null when nil
        try container.encode(worldMappingStatus, forKey: .worldMappingStatus)
    }
}

/// One line of frames.jsonl. Every key is always present (null when absent).
struct FrameRecord: Encodable, Equatable {
    let frameIndex: Int
    let sampleIndex: Int
    let arTimestamp: Double
    let rgb: BlobRecord
    let depthRaw: BlobRecord
    let confidenceRaw: BlobRecord
    let depthSmoothed: BlobRecord
    let confidenceSmoothed: BlobRecord?
    /// Row-major m[row][column] of ARCamera.transform (camera-to-world).
    let cameraTransform: [[Float]]
    /// Row-major K[row][column] of ARCamera.intrinsics (RGB pixel units).
    let cameraIntrinsics: [[Float]]
    let tracking: TrackingRecord

    private enum CodingKeys: String, CodingKey {
        case frameIndex, sampleIndex, arTimestamp, rgb, depthRaw, confidenceRaw
        case depthSmoothed, confidenceSmoothed, cameraTransform, cameraIntrinsics, tracking
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(frameIndex, forKey: .frameIndex)
        try container.encode(sampleIndex, forKey: .sampleIndex)
        try container.encode(arTimestamp, forKey: .arTimestamp)
        try container.encode(rgb, forKey: .rgb)
        try container.encode(depthRaw, forKey: .depthRaw)
        try container.encode(confidenceRaw, forKey: .confidenceRaw)
        try container.encode(depthSmoothed, forKey: .depthSmoothed)
        try container.encode(confidenceSmoothed, forKey: .confidenceSmoothed)
        try container.encode(cameraTransform, forKey: .cameraTransform)
        try container.encode(cameraIntrinsics, forKey: .cameraIntrinsics)
        try container.encode(tracking, forKey: .tracking)
    }
}

/// Explicit accounting of every sampled frame: saved, dropped, or skipped.
struct CaptureCounts: Encodable, Equatable {
    var arFramesReceived = 0
    var sampledFrames = 0
    var savedFrames = 0
    var droppedSampledFrames: Int { droppedSampleIndices.count }
    var skippedMissingDepth: Int { skippedSampleIndices.count }
    /// Sampled but rejected because the bounded writer queue was full.
    var droppedSampleIndices: [Int] = []
    /// Sampled but ARFrame lacked sceneDepth or smoothedSceneDepth.
    var skippedSampleIndices: [Int] = []

    private enum CodingKeys: String, CodingKey {
        case arFramesReceived, sampledFrames, savedFrames, droppedSampledFrames
        case skippedMissingDepth, droppedSampleIndices, skippedSampleIndices
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(arFramesReceived, forKey: .arFramesReceived)
        try container.encode(sampledFrames, forKey: .sampledFrames)
        try container.encode(savedFrames, forKey: .savedFrames)
        try container.encode(droppedSampledFrames, forKey: .droppedSampledFrames)
        try container.encode(skippedMissingDepth, forKey: .skippedMissingDepth)
        try container.encode(droppedSampleIndices, forKey: .droppedSampleIndices)
        try container.encode(skippedSampleIndices, forKey: .skippedSampleIndices)
    }
}

struct SessionManifest: Encodable {
    struct App: Encodable {
        let bundleVersion: String
        let build: String
    }

    /// Hardware model identifier and OS version only; no serial/UDID/device name.
    struct Device: Encodable {
        let modelIdentifier: String
        let systemName: String
        let systemVersion: String
    }

    struct VideoFormat: Encodable {
        let imageWidth: Int
        let imageHeight: Int
        let framesPerSecond: Int
    }

    struct ARKitInfo: Encodable {
        var configuration = "ARWorldTrackingConfiguration"
        let frameSemantics: [String]
        let supportsSceneDepth: Bool
        let supportsSmoothedSceneDepth: Bool
        let worldAlignment: String
        let autoFocusEnabled: Bool
        let videoFormat: VideoFormat
        /// ARSession.run calls after recording started. The app never re-runs or resets.
        let runCallsDuringRecording: Int
        let interruptionsDuringRecording: Int
    }

    struct Sampling: Encodable {
        let requestedSavedFps: Double
        let policy: String
        let writerQueueCapacity: Int
    }

    struct Privacy: Encodable {
        var locationRequested = false
        let statement: String
    }

    var schemaVersion = CaptureSchema.version
    let sessionId: String
    let status: String
    let captureStartedAtUtc: String
    let captureEndedAtUtc: String
    let app: App
    let device: Device
    let arkit: ARKitInfo
    let sampling: Sampling
    let counts: CaptureCounts
    let formats: [String: [String: String]]
    let coordinateConvention: [String: String]
    let privacy: Privacy
    let failureReason: String?

    static let samplingPolicy =
        "save the first ARFrame in each fixed 1/requested_saved_fps slot of ARFrame.timestamp, "
        + "slots measured from the first ARFrame after Start; never adapted during capture"

    static let privacyStatement =
        "No Location permission is requested and no GPS/location is intentionally recorded. "
        + "JPEGs are encoded from ARFrame.capturedImage without EXIF location. "
        + "Data stays on device until the user exports it."

    static let formatDescription: [String: [String: String]] = [
        "rgb": [
            "codec": "jpeg", "quality": String(CaptureSchema.jpegQuality),
            "color_space": "sRGB", "source": "ARFrame.capturedImage",
            "orientation": "sensor_native_landscape (no rotation applied; matches camera_intrinsics)",
        ],
        "depth_raw": [
            "source": "ARFrame.sceneDepth.depthMap", "dtype": "float32",
            "byte_order": "little", "units": "meters", "layout": "row-major, origin top-left, no padding",
        ],
        "depth_smoothed": [
            "source": "ARFrame.smoothedSceneDepth.depthMap", "dtype": "float32",
            "byte_order": "little", "units": "meters", "layout": "row-major, origin top-left, no padding",
        ],
        "confidence_raw": [
            "source": "ARFrame.sceneDepth.confidenceMap", "dtype": "uint8",
            "values": "ARConfidenceLevel raw values: 0=low, 1=medium, 2=high",
            "layout": "row-major, origin top-left, no padding",
        ],
        "confidence_smoothed": [
            "source": "ARFrame.smoothedSceneDepth.confidenceMap (null per frame when unavailable)",
            "dtype": "uint8", "values": "ARConfidenceLevel raw values: 0=low, 1=medium, 2=high",
            "layout": "row-major, origin top-left, no padding",
        ],
    ]

    static let coordinateConventionDescription: [String: String] = [
        "world": "native ARKit world frame, gravity alignment: +Y up, meters, origin at session start",
        "camera": "native ARKit camera frame: +X right, +Y up, -Z viewing direction (sensor landscape)",
        "camera_transform":
            "ARCamera.transform unchanged (camera-to-world), serialized row-major m[row][col]; translation is column 3",
        "camera_intrinsics":
            "ARCamera.intrinsics unchanged, serialized row-major [[fx,0,cx],[0,fy,cy],[0,0,1]] in rgb pixel units",
        "image_pixels":
            "u right, v down, origin top-left of rgb; depth maps share the rgb field of view at lower resolution",
        "conversion": "none in app; COLMAP/OpenCV conversion belongs to offline tooling",
    ]
}
