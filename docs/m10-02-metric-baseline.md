# M10-02 ARKit LiDAR / RGB-D metric baseline

Refs #129 / Parent #126. WSL2 Ubuntu 24.04, RTX 4070 SUPER (not used: all
runs are CPU). Parameters were committed in
[`configs/m10-02-baseline-v1.json`](../configs/m10-02-baseline-v1.json)
(commit `6fe3425`) before any ROI render, smoke or baseline output existed;
runs used code commit `e9d8ab8` with a clean tracked tree.

- Runner: `scripts/m10_baseline.py` (`.venv-m10-rgbd`, Python 3.12.3, Open3D
  0.19.0 CPU, [`configs/m10-rgbd-requirements.txt`](../configs/m10-rgbd-requirements.txt))
- Checks: `scripts/m10_baseline_checks.py` (frozen-ROI validation, convention smoke)
- Evaluation: unmodified `scripts/m10_evaluate.py` (`.venv-m10`)
- Compact results: [`docs/m10-02-results/`](m10-02-results/) ·
  Gate-3 pins: [`configs/m10-gate3-baselines-v1.json`](../configs/m10-gate3-baselines-v1.json)

```bash
.venv-m10-rgbd/bin/python scripts/m10_baseline.py l0 --capture capture-a --tier full \
  --out results/m10/m10-02/candidates/capture-a/arkit-lidar-raw/full/run1
.venv-m10-rgbd/bin/python scripts/m10_baseline.py l1 --capture capture-a --tier full \
  --variant primary --out results/m10/m10-02/candidates/capture-a/arkit-rgbd-tsdf/full-primary/run1
.venv-m10/bin/python scripts/m10_evaluate.py evaluate <run>/candidate.json --out <eval dir>
.venv-m10/bin/python scripts/m10_evaluate.py summarize docs/m10-02-results/*/*/*.json \
  --baselines configs/m10-gate3-baselines-v1.json
```

## Inputs and integrity

Every run re-verified the canonical dataset (all file hashes, no unlisted
files), the package identity, the poses hash, ROI and tiers against the frozen
record, and that the bake-off config hash equals the frozen one. Packages were
not touched. A and B were processed separately; nothing was registered or merged.

## Frozen ROI validation (before reconstruction)

Sparse native LiDAR sample (every 5th frame, high confidence, 300k points):

| | A | B |
| --- | --- | --- |
| robot-band radius p99 / p99.9 | 0.158 / 0.171 m | 0.132 / 0.157 m |
| band points 0.22–0.24 m (just outside) | 0 | 0 |

Observation: the robot stands on a round pedestal (top ≈ support −0.4075 m,
radius ≈ 0.15 m); the floor (≈ −0.91 m) is outside the ROI. The robot is
inside the cylinder and not clipped; background inside the ROI is limited to
the pedestal and, in B, a thin vertical structure near the cylinder edge and
a small point cluster about 0.2 m above the support. ROI unchanged.

## Convention smoke (5 frames of the small tier)

| | A | B |
| --- | --- | --- |
| median L0 point → TSDF vertex | 2.2 mm | 2.5 mm |
| support normal vs +Y | 0.5° | 1.6° |
| ROI mesh extent | 0.32 × 0.13 × 0.28 m | 0.30 × 0.14 × 0.29 m |

PASS: TSDF (Open3D, integer pixel centres, OpenCV extrinsic) agrees with the
M9-validated back-projection; not mirrored, not upside-down, meters.

## Measured results (robot band, frozen evaluator)

| candidate | points / faces | 5 mm voxels | extent p1–p99 m (x/y/z) | sector cov | components (largest) | thickness p50/p90 mm | runtime s | peak RAM MB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A L0 full | 10.05M pts | 13558 | 0.257/0.098/0.253 | 0.704 | 1 (1.000) | 1.43/2.39 | 1.2 | 952 |
| A L1 full | 716k faces | 3035 | 0.201/0.088/0.225 | 0.667 | 2 (0.974) | 0.24/0.84 | 2.1 | 868 |
| B L0 full | 9.14M pts | 13704 | 0.219/0.217/0.236 | 0.750 | 3 (0.978) | 1.42/2.45 | 1.0 | 722 |
| B L1 full | 697k faces | 2988 | 0.169/0.221/0.191 | 0.565 | 3 (0.940) | 0.24/0.88 | 2.1 | 942 |

L0 keeps 48.7 % (A) / 50.3 % (B) of depth pixels (high confidence); no
invalid depth. L1 meshes have 0 non-manifold edges and ≤ 0.008 % degenerate
ROI faces; most faces are background within 1 m (ROI faces: 25.7k / 25.3k).
Voxel counts of a thick point cloud and a thin surface are not comparable
counts of "detail". Raw-depth TSDF diagnostics are within 5 % of primary on
every tabulated metric (never promoted). L0 small/medium/large tiers are in
the compact results as same-tier Gate-3 references.

## Visual review (all frozen renders, both candidates per capture)

The reviewer knew candidate identities (point cloud vs mesh is visually
obvious), so the review was not blind.

- A: a single coherent body (rectangular column about 0.06 × 0.12 m, top
  plate about 0.15 m wide, small side parts at 5 cm); slices show one wall per
  side, no doubled walls or ghost copies; L1 is thinner and cleaner.
- B: a coherent body; at 2–5 cm the +x wall is about 1 cm thick in L0 and
  the −x wall is sparsely covered; L0 shows streaks from the body to the
  pedestal edge (likely depth-discontinuity pixels); L1 shows a single +x wall
  and a partial −x wall. No ghost copy of the body was seen. A thickened wall
  is consistent with mild smear or with oblique-view noise; the data here
  cannot separate them (B loop closure was not established in M9).

## Gate status (frozen gates)

| | gate 1 | gate 2 | gate 3 | gate 4 | gate 5 |
| --- | --- | --- | --- | --- | --- |
| A L0 | PASS (byte-identical repeat) | PASS (review) | BASELINE | PASS | N/A (no mesh) |
| A L1 | PASS (byte-identical repeat) | PASS (review) | REVIEW → PASS (ratio 0.947) | PASS | PASS |
| B L0 | PASS (byte-identical repeat) | PASS (review) | BASELINE | PASS with observation | N/A (no mesh) |
| B L1 | PASS (byte-identical repeat) | PASS (review) | **FAIL** (ratio 0.753 < 0.8) | PASS with observation | PASS |

Pose residuals are 0 by construction (native ARKit poses); this is the
documented asymmetry, not evidence of accuracy. Interpretation of the B L1
gate-3 FAIL (hypothesis, not measured): L0 sector coverage also counts
discontinuity streaks and sparse stray points that TSDF fusion removes, so the
L0 reference may overstate coverage; the frozen rule is applied unchanged.

## Gate-3 baseline identity

Per the M10-01 contract the reference is L0 (`arkit-lidar-raw`) of the same
capture and tier, pinned by candidate_id + result SHA-256 for all four tiers of
both captures in `configs/m10-gate3-baselines-v1.json`; for example
`A-candidate/arkit-lidar-raw/full/high-confidence-raw` →
`14ebb38e…bf126`. L1 is never the reference.

## Reproducibility

Repeat runs (L0 full, L1 primary, both captures) produced byte-identical
`cloud.ply` / `mesh.ply` / `poses.jsonl` / logs, and identical evaluation
metrics. Determinism is verified on this machine and environment only.

## Outcome

**Outcome A — usable metric baseline**: both captures have a coherent L0
metric baseline (gates 1–2 pass, one coherent body in review), pinned as the
Gate-3 reference. L1 is coherent for both; B L1 fails gate 3 against L0.

## Not claimed

METRIC_NATIVE means geometry comes directly from metric ARKit depth and
poses; no fitted scale was applied. No dimensional or absolute accuracy, no
Fusion suitability, no A/B alignment is established.
