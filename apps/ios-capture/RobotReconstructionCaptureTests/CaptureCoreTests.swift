import simd
import XCTest

@testable import RobotReconstructionCapture

final class CaptureCoreTests: XCTestCase {
    private var tempDirectory: URL!

    override func setUpWithError() throws {
        tempDirectory = FileManager.default.temporaryDirectory
            .appendingPathComponent("rrcapture-tests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: tempDirectory, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: tempDirectory)
    }

    // MARK: - Matrix serialization

    func testTransformSerializesRowMajorWithTranslationInLastColumn() {
        var m = matrix_identity_float4x4
        m.columns.0 = SIMD4<Float>(0, 1, 0, 0)  // camera +X -> world +Y
        m.columns.1 = SIMD4<Float>(-1, 0, 0, 0)
        m.columns.3 = SIMD4<Float>(1, 2, 3, 1)
        let rows = MatrixSerialization.rowMajor(m)
        XCTAssertEqual(rows[0], [0, -1, 0, 1])
        XCTAssertEqual(rows[1], [1, 0, 0, 2])
        XCTAssertEqual(rows[2], [0, 0, 1, 3])
        XCTAssertEqual(rows[3], [0, 0, 0, 1])
    }

    func testIntrinsicsSerializeAsConventionalK() {
        let k = simd_float3x3(
            SIMD3<Float>(1500, 0, 0),  // column 0
            SIMD3<Float>(0, 1501, 0),  // column 1
            SIMD3<Float>(959.5, 719.5, 1))  // column 2: (cx, cy, 1)
        XCTAssertEqual(
            MatrixSerialization.rowMajor(k),
            [[1500, 0, 959.5], [0, 1501, 719.5], [0, 0, 1]])
    }

    // MARK: - Sampling

    func testSamplerSavesFirstFrameOfEachFixedSlot() {
        var sampler = FrameSampler(savedFPS: 5)
        let timestamps = (0..<60).map { 100.0 + Double($0) / 60.0 }  // 1 s at 60 Hz
        let sampled = timestamps.filter { sampler.shouldSample(timestamp: $0) }
        XCTAssertEqual(sampled.count, 5)
        XCTAssertEqual(sampled.first, 100.0)
        for (a, b) in zip(sampled, sampled.dropFirst()) {
            XCTAssertEqual(b - a, 0.2, accuracy: 1.0 / 60.0 + 1e-9)
        }
    }

    func testSamplerIsDeterministicAndSkipsGapsWithoutBursts() {
        var first = FrameSampler(savedFPS: 5)
        var second = FrameSampler(savedFPS: 5)
        let timestamps = [10.0, 10.05, 10.21, 11.5, 11.51, 11.7]
        let a = timestamps.map { first.shouldSample(timestamp: $0) }
        let b = timestamps.map { second.shouldSample(timestamp: $0) }
        XCTAssertEqual(a, b)
        XCTAssertEqual(a, [true, false, true, true, false, true])
    }

    func testSamplerRejectsNonFiniteAndBackwardsTimestamps() {
        var sampler = FrameSampler(savedFPS: 5)
        XCTAssertFalse(sampler.shouldSample(timestamp: .nan))
        XCTAssertTrue(sampler.shouldSample(timestamp: 5))
        XCTAssertFalse(sampler.shouldSample(timestamp: 4))
    }

    // MARK: - Bounded queue

    func testBoundedQueueRefusesBeyondCapacityAndRecovers() {
        let gate = DispatchSemaphore(value: 0)
        let processed = expectation(description: "processed")
        processed.expectedFulfillmentCount = 2
        let queue = BoundedWorkQueue<Int>(capacity: 2, label: "test") { _ in
            gate.wait()
            processed.fulfill()
        }
        XCTAssertTrue(queue.tryReserve())
        queue.submit(1)
        XCTAssertTrue(queue.tryReserve())
        queue.submit(2)
        XCTAssertFalse(queue.tryReserve(), "third job must be refused, not buffered")
        XCTAssertEqual(queue.pendingCount, 2)
        gate.signal()
        gate.signal()
        wait(for: [processed], timeout: 2)
        queue.drain()
        XCTAssertEqual(queue.pendingCount, 0)
        XCTAssertTrue(queue.tryReserve())
        queue.cancelReservation()
        XCTAssertEqual(queue.pendingCount, 0)
    }

    // MARK: - Package layout and path safety

    func testDeterministicFilenamesMatchFrameIndex() {
        XCTAssertEqual(PackageLayout.relativePath(.rgb, frameIndex: 0), "rgb/000000.jpg")
        XCTAssertEqual(PackageLayout.relativePath(.depthRaw, frameIndex: 42), "depth_raw/000042.f32")
        XCTAssertEqual(
            PackageLayout.relativePath(.confidenceSmoothed, frameIndex: 123_456), "confidence_smoothed/123456.u8")
        let id = UUID(uuidString: "6F9619FF-8B86-D011-B42D-00C04FC964FF")!
        XCTAssertEqual(PackageLayout.packageName(sessionID: id), "6f9619ff-8b86-d011-b42d-00c04fc964ff.rrcapture")
    }

    func testPathSafetyRejectsTraversalAndMalformedPaths() {
        for path in ["rgb/000000.jpg", "session.json"] {
            XCTAssertTrue(PackageLayout.isSafeRelativePath(path), path)
        }
        for path in ["", "/etc/passwd", "../x", "rgb/../../x", "rgb//x", "./rgb", "rgb\\x", "rgb/x y", "rgb/é"] {
            XCTAssertFalse(PackageLayout.isSafeRelativePath(path), path)
        }
    }

    // MARK: - Serialization

    func testFrameRecordEncodesEveryKeyIncludingNulls() throws {
        let blob = BlobRecord(path: "rgb/000000.jpg", width: 4, height: 2, sha256: String(repeating: "a", count: 64))
        let record = FrameRecord(
            frameIndex: 0, sampleIndex: 3, arTimestamp: 12.5, rgb: blob, depthRaw: blob, confidenceRaw: blob,
            depthSmoothed: blob, confidenceSmoothed: nil,
            cameraTransform: MatrixSerialization.rowMajor(matrix_identity_float4x4),
            cameraIntrinsics: [[1, 0, 2], [0, 1, 1], [0, 0, 1]],
            tracking: TrackingRecord(state: "normal", reason: nil, worldMappingStatus: "mapped"))
        let data = try CaptureSchema.makeEncoder().encode(record)
        let json = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(
            Set(json.keys),
            [
                "frame_index", "sample_index", "ar_timestamp", "rgb", "depth_raw", "confidence_raw",
                "depth_smoothed", "confidence_smoothed", "camera_transform", "camera_intrinsics", "tracking",
            ])
        XCTAssertTrue(json["confidence_smoothed"] is NSNull)
        let tracking = try XCTUnwrap(json["tracking"] as? [String: Any])
        XCTAssertTrue(tracking["reason"] is NSNull)
        XCTAssertEqual(tracking["world_mapping_status"] as? String, "mapped")
        XCTAssertFalse(String(decoding: data, as: UTF8.self).contains("\n"))
        XCTAssertEqual(try CaptureSchema.makeEncoder().encode(record), data, "encoding must be byte-stable")
    }

    func testSessionManifestHasRequiredKeysAndPrivacy() throws {
        let manifest = makeManifest(counts: CaptureCounts(), status: "complete")
        let data = try CaptureSchema.makeEncoder(pretty: true).encode(manifest)
        let json = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        for key in [
            "schema_version", "session_id", "status", "capture_started_at_utc", "capture_ended_at_utc", "app",
            "device", "arkit", "sampling", "counts", "formats", "coordinate_convention", "privacy",
        ] {
            XCTAssertNotNil(json[key], key)
        }
        XCTAssertEqual(json["schema_version"] as? String, "robot-reconstruction-capture-v1")
        let privacy = try XCTUnwrap(json["privacy"] as? [String: Any])
        XCTAssertEqual(privacy["location_requested"] as? Bool, false)
        let sampling = try XCTUnwrap(json["sampling"] as? [String: Any])
        XCTAssertEqual(sampling["requested_saved_fps"] as? Double, 5)
        let counts = try XCTUnwrap(json["counts"] as? [String: Any])
        XCTAssertEqual(counts["dropped_sampled_frames"] as? Int, 0)
        let depth = try XCTUnwrap((json["formats"] as? [String: Any])?["depth_raw"] as? [String: String])
        XCTAssertEqual(depth["dtype"], "float32")
        XCTAssertEqual(depth["byte_order"], "little")
        XCTAssertEqual(depth["units"], "meters")
    }

    // MARK: - Writer, accounting, finalize

    func testRecorderAccountsForSavedDroppedAndSkippedSamples() throws {
        let writer = try PackageWriter(parentDirectory: tempDirectory, sessionID: UUID())
        let gate = DispatchSemaphore(value: 0)
        let recorder = CaptureRecorder<EncodedFrame>(writer: writer, savedFPS: 5, capacity: 1) { frame, _ in
            gate.wait()
            return frame
        }
        let refuse: () throws -> EncodedFrame = {
            XCTFail("snapshot must not be copied")
            throw PackageError.unsafePath("")
        }
        var outcomes: [IngestOutcome] = []
        outcomes.append(recorder.ingest(timestamp: 1.0, hasDepth: true) { Self.frame(sampleIndex: 0, timestamp: 1.0) })
        outcomes.append(recorder.ingest(timestamp: 1.05, hasDepth: true, snapshot: refuse))  // same slot
        outcomes.append(recorder.ingest(timestamp: 1.2, hasDepth: true, snapshot: refuse))  // queue full
        outcomes.append(recorder.ingest(timestamp: 1.4, hasDepth: false, snapshot: refuse))  // no depth
        gate.signal()
        while recorder.writerBacklog > 0 { usleep(1000) }
        outcomes.append(recorder.ingest(timestamp: 1.6, hasDepth: true) { Self.frame(sampleIndex: 3, timestamp: 1.6) })
        gate.signal()
        XCTAssertEqual(outcomes, [.enqueued, .notSampled, .dropped, .skippedMissingDepth, .enqueued])

        let result = try recorder.finish { counts, status, failure in
            self.makeManifest(counts: counts, status: status, failure: failure)
        }
        XCTAssertEqual(result.status, "complete")
        XCTAssertEqual(result.counts.arFramesReceived, 5)
        XCTAssertEqual(result.counts.sampledFrames, 4)
        XCTAssertEqual(result.counts.savedFrames, 2)
        XCTAssertEqual(result.counts.droppedSampleIndices, [1])
        XCTAssertEqual(result.counts.skippedSampleIndices, [2])
        XCTAssertEqual(writer.records.map(\.frameIndex), [0, 1])
        XCTAssertEqual(writer.records.map(\.sampleIndex), [0, 3])
        XCTAssertEqual(result.packageDigest?.count, 64)
    }

    func testFinalizeWritesSortedChecksumsCoveringEveryFile() throws {
        let writer = try PackageWriter(parentDirectory: tempDirectory, sessionID: UUID())
        try writer.write(Self.frame(sampleIndex: 0, timestamp: 1.0))
        try writer.write(Self.frame(sampleIndex: 1, timestamp: 1.2, smoothedConfidence: false))
        var counts = CaptureCounts()
        counts.arFramesReceived = 12
        counts.sampledFrames = 2
        counts.savedFrames = 2
        let digest = try writer.finalize(manifest: makeManifest(counts: counts, status: "complete"))
        let listing = try String(contentsOf: writer.root.appendingPathComponent("checksums.sha256"), encoding: .utf8)
        let paths = listing.split(separator: "\n").map { String($0.dropFirst(66)) }
        XCTAssertEqual(paths, paths.sorted())
        XCTAssertEqual(paths.count, 9 + 2)  // 9 blobs + session.json + frames.jsonl
        XCTAssertTrue(paths.contains("confidence_smoothed/000000.u8"))
        XCTAssertFalse(paths.contains("confidence_smoothed/000001.u8"))
        XCTAssertFalse(paths.contains("checksums.sha256"))
        XCTAssertEqual(digest, Digest.sha256Hex(Data(listing.utf8)))
        let depth = try Data(contentsOf: writer.root.appendingPathComponent("depth_raw/000001.f32"))
        XCTAssertEqual(depth.count, 4 * 3 * 4)
        let second = depth.withUnsafeBytes { $0.loadUnaligned(fromByteOffset: 4, as: UInt32.self) }
        XCTAssertEqual(UInt32(littleEndian: second), Float(1.25).bitPattern)
    }

    func testWriterRejectsPlaneWithWrongByteCount() throws {
        let writer = try PackageWriter(parentDirectory: tempDirectory, sessionID: UUID())
        let good = Self.frame(sampleIndex: 0, timestamp: 1)
        let bad = EncodedFrame(
            sampleIndex: 0, arTimestamp: 1, rgbJPEG: good.rgbJPEG, rgbWidth: 8, rgbHeight: 6,
            depthRaw: PackedPlane(width: 4, height: 3, data: Data(count: 47)), confidenceRaw: good.confidenceRaw,
            depthSmoothed: good.depthSmoothed, confidenceSmoothed: nil, cameraTransform: good.cameraTransform,
            cameraIntrinsics: good.cameraIntrinsics, tracking: good.tracking)
        XCTAssertThrowsError(try writer.write(bad))
        XCTAssertTrue(writer.records.isEmpty)
    }

    func testFinalizeRejectsBrokenAccounting() throws {
        let writer = try PackageWriter(parentDirectory: tempDirectory, sessionID: UUID())
        try writer.write(Self.frame(sampleIndex: 1, timestamp: 1.0))
        var counts = CaptureCounts()
        counts.sampledFrames = 2  // sample 0 neither dropped nor skipped
        counts.savedFrames = 1
        XCTAssertThrowsError(try writer.finalize(manifest: makeManifest(counts: counts, status: "complete")))
    }

    func testWriteFailureMarksIncompleteAndCountsUnwrittenAsDropped() throws {
        let writer = try PackageWriter(parentDirectory: tempDirectory, sessionID: UUID())
        let recorder = CaptureRecorder<EncodedFrame>(writer: writer, savedFPS: 5, capacity: 4) { frame, _ in
            if frame.sampleIndex == 1 { throw PackageError.invalidPlane("simulated disk error") }
            return frame
        }
        for (i, t) in [1.0, 1.2, 1.4].enumerated() {
            recorder.ingest(timestamp: t, hasDepth: true) { Self.frame(sampleIndex: i, timestamp: t) }
        }
        let result = try recorder.finish { counts, status, failure in
            self.makeManifest(counts: counts, status: status, failure: failure)
        }
        XCTAssertEqual(result.status, "incomplete")
        XCTAssertNil(result.packageDigest)
        XCTAssertEqual(result.counts.savedFrames, 1)
        XCTAssertEqual(result.counts.droppedSampleIndices, [1, 2])
        XCTAssertNotNil(result.failure)
    }

    func testZeroSavedFramesIsIncomplete() throws {
        let writer = try PackageWriter(parentDirectory: tempDirectory, sessionID: UUID())
        let recorder = CaptureRecorder<EncodedFrame>(writer: writer) { frame, _ in frame }
        recorder.ingest(timestamp: 1.0, hasDepth: false) { Self.frame(sampleIndex: 0, timestamp: 1.0) }
        let result = try recorder.finish { counts, status, failure in
            self.makeManifest(counts: counts, status: status, failure: failure)
        }
        XCTAssertEqual(result.status, "incomplete")
        XCTAssertNil(result.packageDigest)
        XCTAssertEqual(result.counts.skippedSampleIndices, [0])
    }

    // MARK: - Helpers

    private static func frame(sampleIndex: Int, timestamp: Double, smoothedConfidence: Bool = true) -> EncodedFrame {
        let depthValues: [Float] = (0..<12).map { 1.0 + Float($0) * 0.25 }
        let depth = depthValues.withUnsafeBufferPointer { Data(buffer: $0) }
        let confidence = Data((0..<12).map { UInt8($0 % 3) })
        return EncodedFrame(
            sampleIndex: sampleIndex, arTimestamp: timestamp,
            rgbJPEG: Data([0xFF, 0xD8, 0xFF, 0xD9]), rgbWidth: 8, rgbHeight: 6,
            depthRaw: PackedPlane(width: 4, height: 3, data: depth),
            confidenceRaw: PackedPlane(width: 4, height: 3, data: confidence),
            depthSmoothed: PackedPlane(width: 4, height: 3, data: depth),
            confidenceSmoothed: smoothedConfidence ? PackedPlane(width: 4, height: 3, data: confidence) : nil,
            cameraTransform: MatrixSerialization.rowMajor(matrix_identity_float4x4),
            cameraIntrinsics: [[6, 0, 4], [0, 6, 3], [0, 0, 1]],
            tracking: TrackingRecord(state: "normal", reason: nil, worldMappingStatus: "extending"))
    }

    private func makeManifest(counts: CaptureCounts, status: String, failure: String? = nil) -> SessionManifest {
        SessionManifest(
            sessionId: UUID().uuidString.lowercased(), status: status,
            captureStartedAtUtc: "2026-01-01T00:00:00Z", captureEndedAtUtc: "2026-01-01T00:00:01Z",
            app: .init(bundleVersion: "0.1.0", build: "1"),
            device: .init(modelIdentifier: "test", systemName: "iOS", systemVersion: "0"),
            arkit: .init(
                frameSemantics: ["sceneDepth", "smoothedSceneDepth"], supportsSceneDepth: true,
                supportsSmoothedSceneDepth: true, worldAlignment: "gravity", autoFocusEnabled: true,
                videoFormat: .init(imageWidth: 8, imageHeight: 6, framesPerSecond: 60),
                runCallsDuringRecording: 0, interruptionsDuringRecording: 0),
            sampling: .init(
                requestedSavedFps: CaptureSchema.requestedSavedFPS, policy: SessionManifest.samplingPolicy,
                writerQueueCapacity: CaptureSchema.writerQueueCapacity),
            counts: counts, formats: SessionManifest.formatDescription,
            coordinateConvention: SessionManifest.coordinateConventionDescription,
            privacy: .init(statement: SessionManifest.privacyStatement), failureReason: failure)
    }
}
