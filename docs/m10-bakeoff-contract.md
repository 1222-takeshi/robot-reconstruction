# M10 Reconstruction Strategy Bake-off: frozen inputs and evaluation contract

Refs #127 / Parent #126. WSL2 Ubuntu 24.04, RTX 4070 SUPER 12GB (no GPU used
in M10-01). This contract was frozen **before any reconstruction method ran**;
no lane may define its own evaluation. Changes require a new config version.

- Contract: [`configs/m10-bakeoff-v1.json`](../configs/m10-bakeoff-v1.json)
- Frozen inputs (generated once, committed):
  [`configs/m10-frozen-inputs-v1.json`](../configs/m10-frozen-inputs-v1.json)
- Tools: `scripts/m10_intake.py`, `scripts/m10_evaluate.py`, `scripts/m10_common.py`
- Environment: `.venv-m10` from [`configs/m10-requirements.txt`](../configs/m10-requirements.txt)

## Inputs (immutable)

| | Capture A | Capture B |
| --- | --- | --- |
| robot | normal orientation | same robot upside-down |
| session | `b4a417d5-b249-44e9-9ae6-8ed232281ff7` | `423dca5c-3ff3-45c7-95df-219b666699b4` |
| package digest | `ce3fb654…3fe6da` | `fb97b21e…250e6d75` |
| frames / AR span | 420 / 83.80 s | 370 / 73.81 s |
| saved fps (requested / observed) | 5 / 5.000 | 5 / 4.999 |
| tracking normal / dropped / skipped | 420 / 0 / 0 | 370 / 0 / 0 |
| RGB / depth | 1920×1440 JPEG / 256×192 | same |

Digests equal the M9-04 record (`docs/m9-04-retrospective-results.json`) and
`verify_rrcapture.py` passes. Packages stay read-only in git-ignored
`capture-data/`. A and B are separate ARKit worlds and are **never combined**
in M10 evaluation: every candidate is an `A-candidate/…` or `B-candidate/…`.

```bash
.venv-m10/bin/python scripts/m10_intake.py   # verify + rebuild/check; exit 1 on any drift
```

A missing package stops intake with the missing capture named (no
substitutes). Re-running re-verifies every canonical file hash (including
`poses/` and `source/`), rejects unlisted files, and requires the recomputed
record to equal the committed frozen record byte-for-byte. That exact check is
pinned to `.venv-m10` (Python 3.12.3, numpy 2.5.3) on this WSL machine; another
BLAS/platform may flip a rounding or histogram-bin boundary and then fails
loudly, never silently. An interrupted build leaves `capture-x.partial`
(read-only files); inspect it, then `chmod -R u+w` and remove it.

## Canonical dataset (`results/m10/datasets/capture-{a,b}/`, ignored)

`rgb/` (original JPEG bytes), `depth/raw`, `depth/smoothed` (float32 LE
meters), `confidence/raw`, `confidence/smoothed` (uint8 0/1/2), `poses/poses.jsonl`
(frame_index, sample_index, ar_timestamp, native `camera_transform`,
`camera_intrinsics`, tracking — values copied unchanged), `source/` (verbatim
session.json, frames.jsonl, checksums.sha256) and `manifest.json` (identity,
verifier summary, formats, conventions, per-file source path and SHA-256, view
tiers, ROI). Every file, including derived `poses.jsonl` and the manifest,
is hashed or text-checked and read-only; the poses hash is also in the
frozen record, and `evaluate` checks it, the dataset identity/ROI/tiers and the
config hash before scoring. Stream files are copies checked against the package checksums and made
read-only; file stem = source `frame_index`. No resizing, recompression or
depth visualisation; method-specific resizing is recorded by each lane.

## Coordinate and scale conventions

Canonical pose = native ARKit `camera_transform`: camera-to-world, row-major
`m[row][col]`, translation in column 3, meters; camera +X right, +Y up, looks
along −Z; world gravity-aligned +Y up, origin at session start, **per capture**.
K is row-major in RGB pixels. OpenCV/COLMAP camera-to-world is
`T · diag(1, −1, −1, 1)` (`m10_common.arkit_c2w_to_opencv_c2w`), applied only
inside method adapters.

Every candidate declares one scale class: `METRIC_NATIVE`,
`METRIC_PRIOR_ASSISTED`, `ARBITRARY_SCALE`, `UNKNOWN`. `ARKIT_WORLD` output is
allowed only for `METRIC_*`. Evaluation frame = the capture's own ARKit world:
`CANDIDATE_LOCAL` geometry is placed there from **camera centres only**
(Kabsch rigid for `METRIC_*`, Umeyama similarity otherwise). Every COMPLETED
candidate must supply poses for exactly its registered frames (≥5, not
collinear); centre RMS, median rotation residual, the fitted scale and a
scale-free fitted scale are reported. A `METRIC_*` claim whose scale-free fit
deviates from 1 by more than 5 % fails gate 2. This placement is needed to apply
one common ROI; it is not A/B registration, never uses the reconstructed
geometry, does not change the scale class, and supports no physical-accuracy
claim.

Known asymmetry: lanes that consume ARKit poses (raw LiDAR, TSDF) get near-zero
residuals by construction, while image-only lanes are compared with ARKit
trajectories, which are a validated reference (M9) but not ground truth. The
5 cm threshold therefore means "consistent with ARKit", not "accurate". A
global fit can still leave locally drifted geometry partly outside the ROI
(robot reaches about 0.17 m of the 0.22 m radius); renders and slices are
reviewed for this.

## View-selection tiers (`pose-fps-v1`)

Inspection (both captures): about two orbits plus top passes, median 2.3°
rotation per saved frame, elevation −5…89°, speed varies, so uniform-time
sampling over-samples slow segments. Rule (poses only, no image content):

1. convergence point = least-squares point closest to all optical axes;
2. eligible = normal tracking and the point projects inside the RGB image
   (A 420/420, B 370/370);
3. greedy farthest-point sampling of unit directions point→camera, starting at
   the first eligible frame, ties to the lowest index; tiers are nested
   prefixes, stored in frame order.

| tier | A max / median gap | B max / median gap | uniform-time reference max gap (A / B) |
| --- | --- | --- | --- |
| small 16 | 25.8° / 10.9° | 25.8° / 10.5° | 34.6° / 33.4° |
| medium 32 | 15.6° / 6.7° | 13.9° / 5.9° | 22.7° / 19.4° |
| large 64 | 8.9° / 3.5° | 8.2° / 3.4° | 13.4° / 15.4° |
| full | all 420 | all 370 | — |

Gap = angle from any eligible view to its nearest selected view. Lanes declare
which tiers they support and must use the exact frozen indices.

## Robot ROI (`pose-convergence-cylinder-v1`)

One region per capture, identical for every method, never tuned per method:
vertical cylinder of radius 0.22 m about the convergence point, from support
−0.03 m to support +0.30 m; the robot band excludes the lowest 0.01 m above
the support. Support height = mode (5 mm bins) of high-confidence raw LiDAR
heights inside the radius, 0–0.25 m below the convergence point, every 5th
frame: A −0.4075 m, B −0.4075 m (floor at about −0.91 m is excluded).
Constants were set after inspecting pose trajectories and a coarse native LiDAR
height/radius distribution (robot about 0.17 m from axis, about 0.12 m tall);
no reconstruction output was seen, and they are frozen before any M10-02 result.
The convergence point is only about 2.3 cm above the support, so intake asserts
it lies at least one bin above the support. A and B both give −0.4075 m: worlds
are unrelated, so this is a coincidence of similar start heights, not an
alignment, and is to be checked visually in M10-02. Known limits: the lowest 1 cm (bottom
contact in A, top contact in B) is outside the robot band; the LiDAR-derived
support makes the ROI sensor-informed, which is shared by all methods.

## Candidate contract (`m10-candidate-v1`)

Required keys: `candidate_id`, `method{name,version,commit}`,
`model{checkpoint,revision_sha256,license}`, `capture{key,label,session_uuid,
package_digest_sha256}` (one capture only), `input{tier,frame_indices}` (exact
frozen tier), `command`, `seed`, `environment`, `status`
(COMPLETED/FAILED/OOM/TIMEOUT), `scale_class`, `coordinate_frame`,
`runtime{wall_clock_s,gpu_time_s,peak_vram_mb,peak_cpu_ram_mb}`,
`artifacts{camera_poses,sparse_points,dense_points,mesh,logs}` as
`{path, sha256}` (relative, inside the run directory),
`registered_frame_indices` (sorted, from the tier), `notes`. Anything missing is
`{"unavailable": "<reason>"}`; `null` is rejected; COMPLETED requires poses. Camera poses are JSONL
`{frame_index, camera_to_world}` in ARKit camera axes. Geometry is PLY
(ASCII or binary LE, triangle faces).

```bash
.venv-m10/bin/python scripts/m10_evaluate.py evaluate <run>/candidate.json --out <dir>
.venv-m10/bin/python scripts/m10_evaluate.py summarize <dir>/result.json ... \
  [--baselines <pinned LiDAR baselines>.json]
```

## Common metrics (robot band in the evaluation frame)

Scored geometry is fixed by artifact type: `dense_points` if declared, else the
mesh surface sampled by area (2.5 mm spacing, seed 20261004, ≤5M samples, ROI
faces), else `sparse_points` (`density_comparable: false`). Density is then
normalized to one centroid per 5 mm voxel, so densifying or thinning points
does not change coverage, continuity or isolation.

- coverage: occupied voxels (5 mm, 1 cm), robust p1–p99 extent, sector coverage
  (36 azimuth × 6 height bins over 0.01–0.16 m above support, ≥2 voxels),
  azimuth coverage, registered/input views;
- continuity: 26-connected 1 cm components of the voxel centroids, significant
  (≥1 %) count, largest component fraction; duplication/smear by slice review;
- noise: isolated-voxel fraction (<2 occupied 5 mm neighbours); raw-point
  points-per-voxel p10/p50/p90 and local thickness p50/p90 (smallest PCA
  eigenvalue of 1 cm voxels with ≥10 points, mm) — density dependent, evidence only;
- mesh (ROI faces, evaluation units): degenerate faces, boundary edges,
  non-manifold edges; whole-mesh vertex/face counts;
- practicality and runtime: artifact bytes and hashes, wall clock, GPU time,
  peak VRAM and RAM as reported by the lane (or unavailable).

Units are meters in the evaluation frame; for arbitrary-scale candidates they
follow the pose-based placement and carry no metric claim. Metrics are
evidence for gates, never combined into one score.

## Visual evaluation

Fixed renders of ROI points, identical limits for all candidates of a capture:
`overview` (elev 30°, azim −60°), `top`, `front_pos_z`, `back_neg_z`,
`side_pos_x`, `side_neg_x`, and horizontal slices at 2/5/8/11 cm above the
support (±3 mm). Every view is right-handed from outside (top and slices look
down −Y, so nothing is mirrored). Deterministic subsample (seed 20261004, ≤200k
points); render SHA-256 values are stored in the result. All renders are
produced for every candidate; none may be omitted or hand-picked.

## Ranking gates (precommitted)

1. **Reproducible completion** — COMPLETED, contract valid, hashes verified,
   frozen tier, exact command, and one repeat run with point/vertex/face counts
   within 1 % (otherwise recorded as nondeterministic and reviewed).
2. **Geometry coherence** — FAIL without pose placement or robot-band geometry,
   if centre RMS > 5 cm, if a `METRIC_*` claim's scale-free scale deviates > 5 %,
   or if the largest component < 50 %; otherwise blind render/slice review.
3. **Robot coverage** — FAIL if registered views < 90 % of the tier or sector
   coverage < 0.8 × the pinned M10-02 raw ARKit LiDAR candidate (same capture
   and tier). The baseline is pinned by `candidate_id` + result SHA-256 in a
   versioned file created after M10-02 and before other lanes are evaluated; it
   is shown as `BASELINE (reference; not evaluated)`.
4. **No duplicated or smeared geometry** — blind slice review; thickness as evidence.
5. **Downstream practicality** — FAIL if faces > 5M, any artifact > 2 GB,
   ROI degenerate faces > 1 % or non-manifold edges > 1 %. Point-only
   candidates show `N/A: no mesh (meshing still required)`, not PASS.

Review protocol: every executed run is submitted (FAILED/OOM/TIMEOUT
included; no best-of-N); every produced artifact is declared; comparisons are
within one capture and one tier; the headline tier is the largest tier
supported by every finalist of that capture; gate 2/4 reviews use anonymized
candidate codes and record verdict and reason per candidate. Results computed
under another config/frozen hash are rejected by `summarize`.

Only candidates passing all gates are compared on secondary factors, in this
order: metric scale class (METRIC_NATIVE > METRIC_PRIOR_ASSISTED >
ARBITRARY_SCALE > UNKNOWN), detail (blind slice review), peak VRAM, runtime.
A visually attractive candidate that fails gate 2 cannot win.

## Not claimed

No reconstruction was run. No absolute, dimensional or sub-mm accuracy, Fusion
eligibility, A/B registration or mesh quality is established. The tooling is
validated on synthetic data only; first real use is M10-02.
