# iPhone RGB + LiDAR capture (M9)

Research capture instrument for `robot-reconstruction-capture-v1` packages.
One continuous ARKit world-tracking session records RGB, raw and smoothed
LiDAR depth, confidence, camera pose, intrinsics and timestamps in one metric
ARKit world frame. Reconstruction happens offline.

- App: `apps/ios-capture/RobotReconstructionCapture.xcodeproj` (Swift, SwiftUI,
  ARKit; no third-party dependencies, no network, no Location permission)
- Schema: `schemas/rrcapture-v1.schema.json` (session.json + frame record)
- Verifier: `scripts/verify_rrcapture.py` (stdlib only, Python >= 3.10; macOS and WSL)
- Point-cloud smoke test: `scripts/rrcapture_to_pointcloud.py` (stdlib only)
- Coordinate-consistency check: `scripts/rrcapture_consistency.py` with
  precommitted thresholds in `configs/rrcapture-consistency-v1.json`

## Build and run (Mac + Xcode)

Requires Xcode 16 or newer (folder-synchronized project) and a LiDAR iPhone
(Pro models with `sceneDepth` support). iOS deployment target: 17.0.

```bash
cd apps/ios-capture
# Unit tests (simulator; ARKit capture itself is not exercised there)
xcodebuild test -project RobotReconstructionCapture.xcodeproj \
  -scheme RobotReconstructionCapture \
  -destination 'platform=iOS Simulator,name=iPhone 16 Pro'
# Device build: set your signing team, optionally a unique bundle id
xcodebuild -project RobotReconstructionCapture.xcodeproj \
  -scheme RobotReconstructionCapture -destination 'generic/platform=iOS' \
  -allowProvisioningUpdates DEVELOPMENT_TEAM=<TEAM_ID> \
  PRODUCT_BUNDLE_IDENTIFIER=<unique.bundle.id> build
```

At launch the app checks
`ARWorldTrackingConfiguration.supportsFrameSemantics([.sceneDepth, .smoothedSceneDepth])`.
If unsupported, capture is disabled and the UI says so.

## Capture behaviour

- One `ARWorldTrackingConfiguration` (`worldAlignment = .gravity`,
  `frameSemantics = [.sceneDepth, .smoothedSceneDepth]`) is run once when the
  app appears. Start/Stop never re-runs or resets the session.
- If the session is interrupted (app backgrounded, camera taken) or fails while
  recording, recording stops immediately; saved frames all belong to one
  uninterrupted world frame: ingestion is frozen on the delegate queue at the
  interruption itself. `arkit.interruptions_during_recording` records it.
- Start is enabled only while the session is delivering frames (it is disabled
  during an interruption and re-enabled when frames resume); a session failure
  (e.g. camera permission denied) is shown and disables Start until the app is
  restarted.
- A frame-copy or write error marks the whole capture `incomplete` (no silent
  partial success); a capture with zero saved frames is also `incomplete`.
  Incomplete packages keep `session.json` with `failure_reason` for diagnosis
  but are rejected by the verifier. Finalization runs as an iOS background task
  so backgrounding the app does not cut it short.
- Sampling is fixed at **5 saved frames per second**
  (`CaptureSchema.requestedSavedFPS`): the first ARFrame in each 0.2 s slot of
  `ARFrame.timestamp`, slots counted from the first frame after Start. It is
  never adapted to scan quality.
- The ARSession delegate queue only copies sampled data (deep copy of
  `capturedImage`, packed depth/confidence planes) and releases the ARFrame.
  JPEG encoding and disk writes happen on a serial writer queue bounded to
  8 frames (`writerQueueCapacity`). When full, the sample is **dropped and
  recorded** in `counts.dropped_sample_indices`; nothing is buffered beyond the
  bound and nothing is lost silently.
- Sampled frames without `sceneDepth`, its confidence map, or
  `smoothedSceneDepth` are recorded in `counts.skipped_sample_indices`.
- Every sampled frame is accounted: saved ∪ dropped ∪ skipped sample indices
  partition `0..<sampled_frames`.
- Frames are saved whatever the tracking state; `tracking.state` /
  `tracking.reason` / `tracking.world_mapping_status` are recorded per frame.
- Stop → drain writer → write `session.json` → write `checksums.sha256` →
  re-validate on device → offer Export.

## Package layout (`robot-reconstruction-capture-v1`)

```text
<session-uuid>.rrcapture/
  session.json            session metadata (pretty JSON, sorted keys)
  frames.jsonl            one JSON object per saved frame (sorted keys)
  checksums.sha256        "<sha256>  <relative path>" per file, sorted by path
  rgb/000000.jpg          JPEG q=0.9, sRGB, sensor-native orientation
  depth_raw/000000.f32    sceneDepth.depthMap
  depth_smoothed/000000.f32
  confidence_raw/000000.u8
  confidence_smoothed/000000.u8   (absent, and null in frames.jsonl, if ARKit omits it)
```

`frame_index` is contiguous from 0 and is the file stem. `sample_index` is the
sampler slot index, so gaps reveal dropped/skipped samples. All paths are
relative POSIX paths of `[A-Za-z0-9_.-]` components.

| stream | encoding |
| --- | --- |
| RGB | JPEG from `ARFrame.capturedImage`, no rotation, no EXIF location; `rgb.width/height` recorded |
| depth | raw Float32, little-endian, meters, row-major, origin top-left, no row padding; size = w × h × 4 |
| confidence | raw UInt8 `ARConfidenceLevel` values 0=low, 1=medium, 2=high (Apple-documented enum); size = w × h |

Dimensions are recorded per frame and never assumed. The checksum listing
digest (SHA-256 of `checksums.sha256`) is shown in the app and printed by the
verifier as `package_digest_sha256`; it identifies the exact package content.

## Pose, intrinsics and coordinate convention

Values are stored exactly as ARKit supplies them; no axis conversion happens in
the app.

- `camera_transform`: `ARCamera.transform` (camera-to-world), serialized as a
  **row-major** nested array `m[row][col]` from the column-major `simd_float4x4`
  (`m[row][col] = simd.columns[col][row]`). The translation (camera position in
  world meters) is column 3; the last row is `[0, 0, 0, 1]`. The verifier
  rejects a transposed matrix whose translation is non-zero (translation lands
  in the last row) and rotations that are not rigid to 1e-4. A transposed pure
  rotation cannot be detected from one matrix; the Swift serializer unit test
  guards that layout.
- `camera_intrinsics`: `ARCamera.intrinsics`, row-major
  `[[fx, 0, cx], [0, fy, cy], [0, 0, 1]]` in **RGB pixel** units of that frame.
- ARKit world: gravity-aligned, +Y up, meters, origin where the session started.
- ARKit camera: +X right, +Y up, camera looks along **−Z**, in the sensor's
  native landscape orientation (same orientation as the stored JPEG).
- Image pixels: u right, v down, origin top-left.
- Depth maps must cover the RGB field of view: the verifier requires the depth
  aspect ratio to match RGB within 1%, otherwise intrinsics scaling is invalid.

Offline back-projection used by `rrcapture_to_pointcloud.py`:

```text
fx', fy', cx', cy' = K scaled by (depth_w / rgb_w, depth_h / rgb_h)
(u, v)             = depth pixel centre (col + 0.5, row + 0.5)
x_cv = (u - cx') / fx' * d,  y_cv = (v - cy') / fy' * d,  z_cv = d
p_camera_arkit     = (x_cv, -y_cv, -z_cv)        # flip Y and Z
p_world            = camera_transform · [p_camera_arkit, 1]
```

`d` is treated as z-depth along the optical axis, as in Apple's "Displaying a
point cloud using scene depth" sample (`K⁻¹ [u, v, 1] · depth`, then flip Y/Z).
Converting to OpenCV/COLMAP camera-to-world is `camera_transform · diag(1, -1, -1, 1)`;
this belongs in offline tooling only. The convention above must be validated on
real captures before it is relied on (protocol below). The 0.5 pixel-centre
offset is a sub-pixel assumption.

## Transfer to the Mac

The package stays inside the app until exported. Options:

1. USB (preferred, reproducible): Finder → iPhone → Files → RR Capture, or
   `xcrun devicectl device copy from --device <id> --domain-type appDataContainer
   --domain-identifier <bundle id> --source Documents/Captures --destination <dir>`.
2. Files app: *On My iPhone → RR Capture → Captures* (file sharing enabled).
3. In the app, **Export** opens the standard share sheet with the package
   directory (AirDrop / Save to Files); confirmed on device in M9-01.

Transport is not trusted: always run the verifier after transfer, before
browsing the package in Finder. Stray files such as `.DS_Store` or `._*`
are reported as unlisted and fail verification by design; delete them only if
they are the sole difference. Store packages
under `capture-data/` (git-ignored); never commit captures.

## Offline verification and point-cloud smoke test

```bash
python3 scripts/verify_rrcapture.py capture-data/<id>.rrcapture
python3 scripts/rrcapture_to_pointcloud.py capture-data/<id>.rrcapture \
  --frames 0 --min-confidence high --output capture-data/out/single.ply
python3 scripts/rrcapture_to_pointcloud.py capture-data/<id>.rrcapture \
  --every 5 --stride 2 --min-confidence high --output capture-data/out/accum.ply
```

The verifier checks schema version and status, required keys, duplicate JSON
keys, checksum coverage (no unlisted or missing files, no symlinks), per-frame
SHA-256, deterministic paths and path safety, contiguous `frame_index`,
strictly increasing `ar_timestamp`, rigid 4×4 transforms, valid K, JPEG size
and absence of an EXIF GPS IFD or XMP GPS properties, allowed `device` keys
only, `arkit.run_calls_during_recording == 0`, depth/RGB aspect ratio,
at least one saved frame, depth = w×h×4 and confidence = w×h bytes,
confidence values ≤ 2, and the saved/dropped/skipped partition. It reports
dropped and skipped counts, tracking-state counts and depth statistics.

The converter verifies the package first, then back-projects selected frames
with no ICP, no pose optimisation and no rescaling. `--min-confidence` is
required (`low` keeps every pixel). Frames with non-normal tracking are excluded
unless `--include-limited-tracking` is given. Output: binary little-endian PLY
(`x y z` float32 meters in ARKit world, `confidence` uchar, `frame_index` uint)
plus a JSON summary on stdout.

## Coordinate validation protocol (before any robot capture)

The synthetic tests prove internal consistency only (they share the convention
they test), so the convention is validated on real data:

1. Capture 10–20 s of a static indoor scene: wall, floor or table, one box, and
   one **asymmetric object with known handedness** (printed text or an
   L-shaped marker). Move slowly with clear yaw changes; keep tracking normal.
   Hold the phone in portrait (the JPEG and camera frame stay sensor-landscape).
2. Verify the package; generate a single-frame and an accumulated cloud.
3. Numeric checks: run the consistency tool (exit 0 pass, 1 fail,
   3 inconclusive, 4 error):

   ```bash
   python3 scripts/rrcapture_consistency.py capture-data/<id>.rrcapture \
     --output capture-data/out/<id>-consistency.json
   ```

   It uses frames with normal tracking and checks, against the precommitted
   v1 thresholds:
   - cross-frame depth reprojection (frame j's points projected into frame i's
     depth) under the documented convention: median ≤ 10 mm and ≥ 90 % of
     residuals within 2 cm;
   - the same under control conventions (u mirrored, v flipped) must be at
     least 3× worse, otherwise the result is `inconclusive` (too little
     parallax or 3D structure — a single plane is mirror-symmetric and cannot
     discriminate);
   - the dominant horizontal level is below every camera, varies ≤ 15 mm across
     frames, and its plane fit tilts ≤ 2° from world +Y with RMS ≤ 10 mm
     (`inconclusive` when no horizontal plane dominates).

   Nearest-pixel depth lookup at ARKit's 256×192 resolution leaves a few
   millimetres of median residual even on exact synthetic data (pinned at
   2–4.5 mm by `test_quantization_floor_at_arkit_resolution`), so a real median
   near 3 mm is consistent with, but does not prove, a quantization-limited
   capture.

   Threshold rationale (v1). The M9-01 capture was used to choose these values,
   so it is a calibration capture, not held-out evidence; later captures are the
   real test and thresholds are not tuned per capture (change them only through
   a new config version — a test pins the config digest):
   - reprojection median ≤ 10 mm: ≈3× the M9-01 result and the quantization
     floor, well below the ≥29 mm seen under wrong conventions;
   - ≥ 90 % within 2 cm: M9-01 had 98.6 %, wrong conventions ≤ 37 %;
   - controls ≥ 3× worse: M9-01 had 9× (v-flip) and 25× (u-mirror);
   - level spread ≤ 15 mm: M9-01 had 10 mm — the tightest margin, expected to
     be the first to need review with more captures;
   - tilt ≤ 2° and RMS ≤ 10 mm: M9-01 had 0.33° and 3.4 mm.

   Known limitations: no occlusion test (occluded points count as residuals,
   which mainly affects the within-2 cm fraction in cluttered scenes); the
   level is the mode of all point heights, so a dominant table top may be
   chosen over the floor (it must still lie below every camera); the ±15 mm
   plane band clips strongly tilted planes, which then fail on spread or
   become `inconclusive`; pairs are positional among normal-tracking frames
   and can span a tracking dropout.
4. Visual checks (any PLY viewer): planes coincide and floor is horizontal,
   walls vertical, no doubled geometry, and the asymmetric object/text is
   **not mirrored**. Optionally reproject points through K into the RGB frame
   to confirm u/v orientation.
5. Record the consistency report digest and observations (including the
   0.5 pixel-centre assumption) in the Issue. If geometry is mirrored or doubled, stop and diagnose the convention
   instead of guessing axis flips.

## Privacy

No Location permission, no network code, no analytics, no accounts. The JPEGs
are encoded from the camera buffer with no metadata, and the verifier rejects
JPEGs with an EXIF GPS IFD or XMP GPS properties (other metadata containers are
not parsed). The `Captures` directory is excluded from iCloud/Finder backup and
uses `completeUntilFirstUserAuthentication` file protection. `device.model_identifier` is the hardware model
string (e.g. `iPhone16,1`), not a unique device identifier. Captures contain
camera imagery of whatever is in view; treat them as personal data and keep
them out of git.

## Reference result (M9-01 smoke capture)

iPhone 17 Pro, iOS 26.5.2, 29.4 s static indoor scene (wall, floor, box,
mouse), 148 saved frames, 0 dropped. `rrcapture_consistency.py` with
`rrcapture-consistency-v1`: **pass** — reprojection median 3.1 mm (98.6 %
within 2 cm) vs controls u-mirror 77.7 mm and v-flip 29.2 mm over 26 pairs;
floor level −0.697 m below all cameras, spread 10 mm, tilt 0.33°, RMS 3.4 mm.
Package digest `fef66ed48a3956f7f20c571797549925317ed5a56317e4fe0e9b70ef84a1682e`,
config sha256 `2bf2ed3f3fe7f0cfd9f96fa7bebd56291998ec51557e7cddad27277d7c3c4c44`.
The capture itself is not committed (personal imagery), so this is a recorded
reference rather than a re-runnable test.

## Visibility-aware consistency (v2, M9-04)

`rrcapture-consistency-v1` counts every residual beyond 2 cm against the
capture, so legitimate occlusion in 360° object scans fails it (M9-03 robot
capture: `reprojection_within_fraction` 0.846 < 0.90; that FAIL stands).
`scripts/rrcapture_consistency_v2.py` with `configs/rrcapture-consistency-v2.json`
adds a visibility model; v1 is unchanged (its script and config are pinned by
SHA-256 in the tests) and remains available.

For each source-frame point reprojected into a target frame,
`r = z_obs − z_pred` with fixed `T = 0.02 m` (the v1 tolerance):

| class | rule | meaning |
| --- | --- | --- |
| CONSISTENT | \|r\| ≤ T | target depth agrees with the predicted surface |
| OCCLUDED | r < −T | target sees a nearer surface; the source point may be hidden |
| CONTRADICTION | r > +T | target sees farther: the predicted point sits in observed-empty space |
| INVALID | — | behind camera, outside image, invalid or low-confidence target depth (counted per reason, never folded into another class) |

Every frame pair is evaluated **in both directions**. Genuine occlusion is
asymmetric (the hidden surface is visible from the other side); a one-sided
pose or depth-scale bias that hides errors as OCCLUDED in one direction shows
up as CONTRADICTION in the reverse direction. `visible = consistent +
contradiction`; pooled fractions use only directed pairs with ≥ 100 visible
comparisons. Reported: attempted / valid / per-class and per-reason counts,
fractions over all valid and over visible, per-pair gap, baseline and view
angle, and source filtering statistics.

Precommitted acceptance (rationale per value is in the config `rationale`;
none was derived from the robot captures):

- **INCONCLUSIVE** when evidence is insufficient: fewer than 5 supported pairs
  or fewer than 2000 pooled visible comparisons (no checks are evaluated); or
  occlusion dominating (more than 50 % of valid comparisons OCCLUDED — an
  a-priori majority rule), which prevents PASS but still lets the checks below
  FAIL on strong contradiction;
- **visible_contradiction_fraction ≤ 0.05** (equivalently
  visible_consistency_fraction ≥ 0.95; the two are complements on the visible
  denominator, and v1's 0.90 over all valid comparisons is not comparable);
- **arkit_best_fitting_convention**: the documented convention must fit at
  least as well as u-mirror / v-flip; controls ≥ 3× worse or INCONCLUSIVE (v1 rule);
- horizontal level, spread, tilt and RMS checks reused unchanged from v1.

Synthetic evidence (`tests/test_rrcapture_consistency_v2.py`, 256×192 depth,
bidirectional). The *expected* column is asserted by the tests; the
*observed* percentages come from a development sweep and are informational
(the tests assert looser bounds). The 0.05 cap was placed after seeing these
synthetic sweeps — synthetic data only, never the robot captures:

| scene | expected (asserted) | observed (informational) |
| --- | --- | --- |
| S1 fully visible | PASS | contradiction 0.35 % |
| S2 foreground occluder | PASS, hidden → OCCLUDED | occluded 13 %, contradiction 0.34 % (v1 FAILs this scene) |
| S3 object present in half the frames | FAIL | contradiction ≈ 18 % |
| S4–S6 u-mirror / v-flip / transposed pose | FAIL | |
| S7 no overlap, S8 too few visible | INCONCLUSIVE | |
| S9 invalid depth | tracked as INVALID | deterministic |
| S10 two processes | byte-identical | |
| depth noise σ 5 mm (with occluder) | PASS | contradiction 1.4–1.8 % |
| depth noise σ 10 mm | FAIL | contradiction 10–11 % |
| alternate-frame forward misregistration 1 / 2 / 5 cm | PASS / FAIL / FAIL | 1.4–2 % / 8–13 % / 42 % |
| depth scale error 2 % / 5 % | PASS / FAIL | 1.6–1.9 % / 13–24 % |
| shipped default sampling, 66-frame walk with occluder | PASS | |
| 66-frame walk: frames 30–39 shifted 5 cm laterally | PASS (known limitation) | pooled contradiction 1.4 %, worst pair 8 % |
| 66-frame walk: lateral drift 1 mm/frame (6.5 cm at end) | PASS (known limitation) | pooled contradiction 1.7 % |

Operating envelope: with T = 2 cm and a 5 % cap the gate assumes real depth
noise well below 1 cm and detects forward misregistration of about 2 cm or a
5 % scale error; 1 cm / 2 % errors are below detection. Because each error lands
OCCLUDED in one direction and CONTRADICTION in the other, only about half of
the erroneous comparisons count against the capture. **Known limitation:**
depth reprojection is weakly sensitive to lateral translation (a lateral shift
over a smooth surface barely changes depth), so localized segment corruption
and slow lateral drift can PASS (pinned by
`test_documented_limitation_lateral_segment_and_drift`). A report-only
`loop_closure_diagnostic` (first vs last frames, both directions; never gates)
is included for human review of drift; per-pair sampling is unchanged from v1. Binomial standard errors quoted
for the support counts assume independent samples and are optimistic for
spatially correlated pixels. A 3×3 depth-discontinuity exclusion was tried on
synthetic scenes during development and rejected because it also discards
smooth oblique surfaces (most valid comparisons in S1); it is not part of v2.
The S2 occluder is a box placed between the cameras and the back wall to create
substantial occlusion; its size was chosen geometrically, not from any capture.

`--perturb transpose_pose|translate_alternate_5cm` applies an in-memory
negative control (files untouched); such runs are labelled
`negative_control: true` and are expected not to PASS.

### Scientific leakage rule and independent physical validation

The M9-03 robot capture (A) motivated v2 and the upside-down robot capture (B)
was taken after the v1 failure, so neither is validation data for v2; both are
evaluated only after v2 is frozen. The independent real-world validation is a
new simple scene, captured after the thresholds above were fixed. Historical
physical acquisition protocol v1 (Attempt 1; retained unchanged below):

- scene: static floor or table, a rigid box, a deliberate foreground occluder
  that hides part of the box/background from some viewpoints, and asymmetric
  printed text; one continuous session, about 10–20 s, moving around the occluder;
- at most 2 attempts, all reported; a retake is allowed only for an operator or
  session problem shown by the verifier (failed verification, interruption,
  limited tracking), never because of a v2 result;
- the capture counts as occlusion-exercising only if v2 reports
  `occluded_fraction_all_valid ≥ 0.05`; otherwise the physical validation is
  INCONCLUSIVE and v2 is not frozen;
- expectations: `verify_rrcapture.py` PASS; v2 PASS with the config above
  unchanged; v1 is run and reported but has no required outcome; both in-memory
  negative controls (`--perturb transpose_pose`, `--perturb
  translate_alternate_5cm`) must not PASS;
- if v2 FAILs or is INCONCLUSIVE, diagnose and stop: no threshold change and no
  robot retrospective evaluation. A FAIL caused by real depth noise exceeding
  the synthetic envelope (σ ≈ 1 cm already fails) means v2 is **not validated**
  for real iPhone captures; it says nothing about capture corruption.

The pre-validation implementation commit and SHA-256 of the v2 script and
config were recorded in #124 before Attempt 1. This is not the final freeze.
Attempt 1 was INCONCLUSIVE (0.63 % occlusion, below 5 %), despite verifier/v2
PASS. Roadmap Option 2 replaces only the acquisition protocol with
[physical protocol v2](m9-04-physical-validation-v2.md); the metric is unchanged.
The old attempt policy above is historical, not permission for another v1 attempt.

**Reproducibility.** Reports are byte-identical for the same inputs and Python
version. v2 uses explicit arithmetic instead of float `sum()` for vector
products, but Python 3.12's compensated `sum()` can still change last-ulp values
in shared v1 helpers between 3.10 and 3.12.
