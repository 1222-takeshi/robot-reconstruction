# MapAnything backside 16-view candidate: internal geometry validation

Issue #106 / M5 #47 / M7 #49. The experiment used the frozen canonical
backside selection and the already validated #99 MapAnything GPU contract. It
did not run image extraction, matching, reconstruction a second time, or
front/back registration.

## Result

**Outcome A — usable complementary backside candidate.** The single candidate
has complete 16/16 view export, finite and structurally consistent COLMAP
data, a chronological camera path without duplicate/collapsed centers or
robustly flagged jumps, and a multi-view mesh whose neighboring source-view
meshes show descriptive same-scene proximity. Its images show materially
different sides of the robot from main-front while retaining visible common
rigid structures (wheels and chassis/board assembly). This is sufficient to
justify a separate, bounded front/back registration feasibility experiment;
it does not establish that registration will succeed.

Candidate state: **metric-validation-pending / complementary-coverage**.
Physical dimensions are not requested yet. Neither candidate is aligned,
metric-validated, Fusion-eligible, or claimed to be a complete/correct robot
model.

## Frozen input and execution provenance

- Canonical source: `configs/selections/backside-v1.json`; 39 kept frames.
- Prepared metadata SHA-256:
  `88d99c8dcf9275a6253065486f63adf5bf808f725cd6604c8dd4ad419252e340`.
- Canonical selection SHA-256:
  `501efa5902620b446cb29344ee2a3ea604404b68ee6774ac0fc5552ffbf5fd15`.
- Exactly 16 chronologically evenly spaced views were precommitted using
  `floor(i * (N - 1) / 15)`, `i=0..15`, `N=39`; indices are
  `0, 2, 5, 7, 10, 12, 15, 17, 20, 22, 25, 27, 30, 32, 35, 38`. The
  filenames, timestamps, and individual hashes are recorded in Issue #106.
- Materialized input-manifest SHA-256:
  `fc7929e083bd975c9c912335327fef466b6554a708355200dd34ef9d1e9f7925`.
  The selected file set and image hashes match the Issue precommit. A
  pre-inference Issue comment corrected the earlier transcription of this
  JSON manifest digest; selection and per-image values did not change.
- Upstream: MapAnything `3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9`.
- Environment: `/home/mtake/.venvs/mapanything-1.1.4-gpu`, Torch
  `2.14.0+cu130`, CUDA `13.0`, NVIDIA GeForce RTX 4070 SUPER, 12,282 MiB.
- Apache checkpoint revision
  `00f9c245bbcb60522d1ed7f9e9d88462c6e3f38a`, model SHA-256
  `fa06c0fdccefc5048e072c85935d5789b1e36b307f3859033c17f9dcb9fd5201`.
- One inference/export attempt only; seed 42, memory-efficient inference,
  minibatch 1, bf16 AMP, COLMAP and GLB export. Wall time 29 seconds; sampled
  total VRAM peak 8,728 MiB (includes non-process baseline). The invocation
  was wrapped in `flock -n /tmp/robot-reconstruction-heavy.lock`; the child
  ran and the wrapper exited 0. A separate contemporaneous lock-acquired
  marker was not retained, so the lock evidence is the recorded wrapper
  invocation and successful child log, not a standalone marker artifact.
- Exact invocation is recorded in the ignored run manifest and Issue #106.
  `HF_HUB_OFFLINE=1` selected the already cached Apache checkpoint revision;
  its SHA-256 was verified before execution.

## Artifact integrity and structure

All candidate files are isolated under the Git-ignored
`results/mapanything/backside/gpu-run-v1/` directory. Primary output hashes:

| Artifact | SHA-256 |
|---|---|
| `run-001-output/dense_mesh.glb` | `919f2402aed7350a4ad8186a349729748ccef8181bfdaf39932a3849dfe0ef4a` |
| `run-001-output/sparse/cameras.bin` | `b7dc96b3e6a37971ef8eecedc755fb6c62f6bcf0d0558332a13575c3b71b4f3b` |
| `run-001-output/sparse/images.bin` | `634e0d3c0544895a56710e8874198aa7d38eee341dbb934abe26bcc9f2eab1c8` |
| `run-001-output/sparse/points3D.bin` | `04addef2756be7bc5c03cbeb9edc0786abbe63e7f2dbf473696de14f8c8b94a7` |
| `run-001-output/sparse/points.ply` | `1e0332bae57e517ccf5c25a3ff5397672b1c74491b1df166db93f4be513903e1` |

The run produced 16 registered images, 254,137 Point3D records and 1,500,775
observations. There are 16 per-image `PINHOLE` cameras at 294×518 pixels.
Camera and point values are finite; quaternion/rotation, track-reference and
image-membership checks report no integrity issues. Per-image Point3D support
ranges from 51,366 to 129,709 observations. The three lowest-support views are
frames 32 (51,366), 34 (52,255), and 40 (57,252); none is unsupported.

Track length (including 568 exported points with empty tracks): min 0, median
4, mean 5.905, p90 14, p95 16, max 16. Counts: length 2 = 21,948; length ≥3
= 218,120; ≥4 = 157,238; ≥6 = 79,390; ≥10 = 54,183. Single-view tracks:
13,501. These exported correspondences are method-specific and are not
independent ground-truth observations.

The exported 2D–3D reprojection diagnostic over 1,500,775 observations has
mean `0.00002271 px`, median `0.00001526 px`, p90 `0.00004547 px`, p95
`0.00006385 px`, p99 `0.00014086 px`, and maximum `0.00025472 px`. These
near-zero residuals are **export-specific self-consistency**, not directly
comparable to ordinary feature-based SfM residuals and not independent
evidence of physical accuracy.

## Camera trajectory and intrinsics

Views are ordered by the prepared source timestamps, 2.0–21.5 seconds. The
robust trajectory extent is the p95 of all pairwise camera-center distances:
3.560 arbitrary units. Consecutive center steps have median 0.767 units
(0.2155 of robust extent), range 0.0817–1.235 units (0.0229–0.3469 of
extent). The 0.0817 step is between the 15–16 second views and does not
coincide with a pose collapse. Consecutive rotations have median 16.64° and
maximum 41.98° (16–17.5 seconds). No duplicate centers or upper-MAD center /
angular-speed outliers were found. The largest rotation occurs as the source
view moves toward a higher/top-down perspective and is not, by itself, a
trajectory failure.

All 16 camera models are finite `PINHOLE`. `fx` ranges 539.54–550.50 px and
`fy` 540.14–550.95 px; principal point ranges are `cx` 144.90–145.49 and
`cy` 257.41–258.23 on the 294×518 exported image grid. These are internally
consistent export parameters, not calibrated ground truth.

## Mesh, scene transforms, and cross-view geometry

The GLB contains 16 separately stored per-view scene meshes, 2,253,670
vertices, and 4,375,712 triangular faces. The pinned exporter sorts input
image paths and adds per-view meshes in prediction order; the validator maps
`geometry_N` to the Nth chronologically sorted manifest image and records the
GLB scene transform. World-space geometry is calculated by applying each
node transform; the recorded transforms are the common 180° X-axis
orientation correction. The mesh and render are diagnostics only; original
GLB and COLMAP files were not modified.

No source node is watertight (not required for this multi-view scene mesh).
Across separately evaluated nodes there are 500 triangle-connectivity
components; this is **not** a count of physical robot fragments because no
cross-view welding is performed. Per-node largest component face fraction has
median 0.480 (range 0.324–0.961). There are 131,982 boundary edges, no
non-manifold edges, two zero-area faces, one duplicate vertex, no unreferenced
vertices, and no duplicate faces.

The combined 1–99 percentile scene-extent diagonal is 6.932 arbitrary units
versus 9.759 for the full extent (ratio 0.710). The top 1% of occupied 16³
voxels contains 14.2% of sampled mesh vertices. Sparse-point 1–99 extent is
7.944 units versus full 9.760 (ratio 0.814). These robust summaries show a
long-tail/outlier contribution but do not identify whether an individual
surface is robot, workbench, or background.

A deterministic diagnostic compares 512 evenly indexed vertex samples per
node in the GLB's already shared coordinate frame. Across 120 node pairs the
median of pairwise median nearest-vertex distances is 2.30% of the combined
1–99 extent; for the 15 chronologically adjacent view pairs, pair medians
range 0.76–1.97% (median about 1.25%). This is only approximate vertex
proximity: it does not establish point correspondence, visibility, shared
physical surface, or a pass threshold. The aggregate component count and this
proximity metric are not used alone to accept the candidate.

No pre-existing backside verified 2D–2D correspondence artifact was supplied
or generated in this Issue. The pairwise image-evidence diagnostic is
therefore explicitly `not analyzed`; no feature extraction or matching was
run.

## Visual and coverage review

Ignored renders/contact sheet:

- `results/mapanything/backside/gpu-run-v1/geometry-validation-v1/renders/source-16-view-contact-sheet.jpg`
- `results/mapanything/backside/gpu-run-v1/geometry-validation-v1/renders/mesh-geometry-views.png`
- `results/mapanything/backside/gpu-run-v1/geometry-validation-v1/renders/mesh-vertex-color-views.png`

The source contact sheet shows a continuous sequence from oblique/side views
to higher and near-top-down views. The robot's paired wheels, brown/orange
chassis plate, and exposed electronics are visible. The geometry renders show
a recognizable central robot-like structure, with thin/disconnected-looking
surfaces extending around it; the source includes a green work mat and room
background. This is a visible background/artifact risk, but the diagnostics
do not establish that background dominates the reconstructed object, and no
geometry was cleaned or masked. M6 is not started here.

Main-front and backside are separate captures and their arbitrary-scale
coordinate systems are not aligned. The contact sheets show complementary
surfaces and potential common rigid structures (wheels, chassis perimeter,
boards/wiring), enough to justify attempting a later similarity-registration
diagnostic. They do not prove sufficient 3D overlap or exact image-level
correspondence. No Sim(3), candidate fusion, or front/back mesh merge was
performed. Whole-object coverage remains unverified.

## Limitations and next step

- No physical camera-pose ground truth, known scale, rigid measurement, or CAD
  dimensional validation.
- Export reprojection is not an independent SfM accuracy metric.
- Backside pairwise verified-match evidence was unavailable; cross-view vertex
  proximity is descriptive only.
- Background surfaces and the usefulness of the visible overlap have not been
  isolated/registered.
- Neither candidate is Fusion-eligible; physical dimensions are not requested
  until a combined front/back candidate passes internal validation.

Exactly one recommended next experiment: **M7: register MapAnything
main-front and backside candidates**. Preserve both originals, estimate a
Sim(3) from reliable overlapping geometry/correspondences without assuming
equal scale, and validate merged coverage independently. Do not begin it in
Issue #106.
