# M10-02 ARKit LiDAR / RGB-D metric baseline

Refs #129 / Parent #126. WSL2 Ubuntu 24.04, RTX 4070 SUPER (not used: all
runs are CPU). Parameters were committed in
[`configs/m10-02-baseline-v1.json`](../configs/m10-02-baseline-v1.json)
(commit `6fe3425`) before any ROI render, smoke or baseline output existed.
Reported runs, ROI validation and smoke use code commit `d2678ab`. Candidate
manifests record the commit and a clean-tree check (runs refuse a dirty tree);
the ROI/smoke JSONs record only the commit and were run immediately after
`git status --porcelain` was confirmed empty. A first execution at
`e9d8ab8` (before review fixes) produced byte-identical geometry and identical
metrics; it is superseded, kept only in git-ignored results.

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
.venv-m10/bin/python scripts/m10_evaluate.py summarize $(find docs/m10-02-results -name '*.json') \
  --baselines configs/m10-gate3-baselines-v1.json
```

## Inputs and integrity

Every run re-verified the canonical dataset (all file hashes, no unlisted
files), package identity, poses hash, ROI and tiers against the frozen record,
and that the bake-off config hash equals the frozen one. Packages were not
touched. A and B were processed separately; nothing was registered or merged.

## Frozen ROI validation (before reconstruction)

Sparse native LiDAR sample (every 5th frame, high confidence, 300k points):

| | A | B |
| --- | --- | --- |
| robot-band radius p99 / p99.9 | 0.158 / 0.171 m | 0.132 / 0.157 m |
| band points 0.22–0.24 m (just outside) | 0 | 0 |

Observation: the robot stands on a round pedestal (top ≈ support −0.4075 m,
radius ≈ 0.15 m); the floor (≈ −0.91 m) is outside the ROI. The robot is
inside the cylinder and not clipped. Background inside the ROI: the pedestal
and, in B, a thin vertical structure near the cylinder edge and a small point
cluster about 0.2 m above the support. ROI unchanged.

## Convention smoke (5 frames of the small tier)

| | A | B |
| --- | --- | --- |
| median L0 point → TSDF vertex | 2.2 mm | 2.5 mm |
| signed support normal vs +Y | 0.9° | 2.4° |
| ROI mesh extent | 0.32 × 0.13 × 0.28 m | 0.30 × 0.14 × 0.29 m |

PASS. The L0 back-projection is the M9-validated convention; the TSDF
(Open3D, integer pixel centres, OpenCV extrinsic) agrees with it within a
few mm, so the TSDF path is not mirrored or rotated relative to it. The signed
normal test (TSDF triangles face the observing cameras) shows the support
surface faces +Y, i.e. upright with cameras above. The precommitted extent
bound (< 0.5 m) is structurally implied by the ROI and is weak evidence only.
Synthetic tests pin the −0.5 px shift (slanted plane: residual minimum at the
used convention, about 2× worse at ±0.5 px) and the normal orientation.

## Measured results (robot band, frozen evaluator)

| candidate | points / faces | 5 mm voxels | extent p1–p99 m (x/y/z) | sector cov | components (largest) | thickness p50/p90 mm | wall s | peak RAM MB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A L0 full | 10.05M pts | 13558 | 0.257/0.098/0.253 | 0.704 | 1 (1.000) | 1.43/2.39 | 1.4 | 923 |
| A L1 full | 716k faces | 3035 | 0.201/0.088/0.225 | 0.667 | 2 (0.974) | 0.24/0.84 | 2.2 | 861 |
| B L0 full | 9.14M pts | 13704 | 0.219/0.217/0.236 | 0.750 | 3 (0.978) | 1.42/2.45 | 1.3 | 854 |
| B L1 full | 697k faces | 2988 | 0.169/0.221/0.191 | 0.565 | 3 (0.940) | 0.24/0.88 | 2.3 | 935 |

Wall clock: whole `run()` (dataset verification through writing). Peak RAM:
process `ru_maxrss` (includes verification and imports). GPU: none.
L0 keeps 48.7 % (A) / 50.3 % (B) of depth pixels (high confidence); no
invalid depth. L1 meshes have 0 non-manifold edges and ≤ 0.008 % degenerate
ROI faces; most faces are background within 1 m (ROI faces 25.7k / 25.3k).
Voxel counts and sector coverage of a thick point cloud and a thin sampled
surface are not comparable measures of detail: a cloud with stray points
occupies more cells. Raw-depth TSDF diagnostics are within 5 % of primary on
every tabulated metric (never promoted). L0 small/medium/large results are the
same-tier Gate-3 references.

## Blind visual review (gates 2 and 4)

An independent read-only reviewer saw only six anonymized contact sheets (all
frozen renders) and the precommitted checklist; the code→candidate mapping
was kept outside its view. Point clouds vs meshes remain visually
distinguishable, and the reviewer inferred the two sessions from axis ranges.

| candidate | gate 2 | gate 4 | reviewer observations |
| --- | --- | --- | --- |
| A L0 | PASS | PASS with observation | walls about 5 mm thick, partly doubled near corners at 5 cm; thick pedestal rim |
| A L1 | PASS | PASS | single thin walls at 2/5/8 cm; small sliver just outside the pedestal |
| B L0 | PASS | **FAIL** | walls about 1 cm thick at 2/5 cm (+x side) with strays; second offset arc at the pedestal rim (ghost-like); diagonal streaks from body to pedestal |
| B L1 | PASS | PASS with observation | single thin wall at 2 cm with a gap on −x; ragged 5 cm slice; floating cluster above robot |
| A L1 raw-depth (diag.) | PASS | PASS | as A L1 |
| B L1 raw-depth (diag.) | PASS | PASS with observation | as B L1 |

The reviewer called B L0 FAIL vs A L0 PASS-with-observation borderline and did
not count small floaters/slivers as gate-2 failures (none resembles a copy of
the robot).

## Gate status (frozen gates)

| | gate 1 | gate 2 | gate 3 | gate 4 | gate 5 |
| --- | --- | --- | --- | --- | --- |
| A L0 | PASS | PASS | BASELINE | PASS (obs.) | N/A (no mesh) |
| A L1 | PASS | PASS | PASS (ratio 0.947 ≥ 0.8; automatic check, then review) | PASS | PASS |
| B L0 | PASS | PASS | BASELINE | **FAIL** | N/A (no mesh) |
| B L1 | PASS | PASS | **FAIL** (ratio 0.753 < 0.8) | PASS (obs.) | PASS |

Gate 1: every candidate (all tiers, both captures, diagnostics) was run twice;
all geometry, pose and log artifacts were byte-identical and all evaluation
metrics equal. Pose residuals are 0 by construction (native ARKit poses), the
documented asymmetry, not evidence of accuracy.

Hypothesis (not measured): B L0's thick walls, rim arc and streaks come from
depth-discontinuity pixels and/or slow pose drift in B (loop closure was not
established in M9); the same stray points raise L0 sector coverage, which
would explain B L1's gate-3 FAIL against L0. The frozen rules were applied
unchanged.

## Gate-3 baseline identity

Per the M10-01 contract the reference is L0 (`arkit-lidar-raw`) of the same
capture and tier, pinned by candidate_id + result SHA-256 for all four tiers of
both captures in `configs/m10-gate3-baselines-v1.json`, e.g.
`A-candidate/arkit-lidar-raw/full/high-confidence-raw` → `1cc75aaa…` and
`B-candidate/arkit-lidar-raw/full/high-confidence-raw` → `442659c1…`.
L1 is never the reference.

Disclosure for every later lane: L0 keeps every high-confidence pixel,
including stray points; streaks from the body to the pedestal were observed
in B L0 (their cause is a hypothesis, above). Such points can make L0 sector
coverage overstate true robot coverage, most visibly for B. A later gate-3 FAIL on B must be read with this in mind; the
reference cannot change without a contract v2. The B reference carries a
blind gate-4 FAIL (recorded in the pin file).

## Outcome

**Outcome A — usable metric baseline (as precommitted), with a recorded B
condition.** The precommitted Outcome-A rule ("L0 passes gates 1–2 and blind
review shows one coherent robot body") holds for both captures, and the
Gate-3 baselines are pinned. Condition carried forward: the B reference (L0)
fails blind gate 4 (thick walls, rim ghost arc, streaks) and B L1 fails gate 3
against it, so B-side gate-3 results of later lanes must be read with the
disclosure above. Capture A is clean on every applicable gate.

## Not claimed

METRIC_NATIVE means geometry comes directly from metric ARKit depth and poses;
no fitted scale was applied. No dimensional or absolute accuracy, no Fusion
suitability, no A/B alignment is established. Determinism is verified on this
machine and environment only.
