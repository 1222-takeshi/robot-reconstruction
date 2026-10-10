# M11-01 provenance — metricize frozen COLMAP with the ARKit camera trajectory

Issue #147 (parent #146). Transform the immutable M10-07 COLMAP reconstruction
(ARBITRARY_SCALE / CANDIDATE_LOCAL) into the ARKit metric world with one
positive-scale Sim(3) per capture, estimated only from FIT camera centres and
validated on HELD-OUT cameras.

## Inputs (pinned by sha256 in the protocol)

- M10-07 canonical `A-primary` / `B-primary` (candidate, poses, dense `fused.ply`,
  `sparse_points.ply`, input manifest); `rerun` poses/dense/sparse must be byte
  identical to the primary. Registered frames: A 64 of 64, B 62 of 64 (tier frames
  350 and 351 were not registered by COLMAP).
- ARKit: frozen M9 `poses.jsonl` (hash in `configs/m10-frozen-inputs-v1.json`),
  matched by `frame_index == sample_index == COLMAP image stem`; the RGB sha256 of
  every COLMAP input image equals the ARKit capture manifest.
- Camera poses in M10-07 `poses.jsonl` are COLMAP-world camera-to-world matrices
  already expressed with ARKit camera axes (`colmap_pose_to_m10`), so the camera
  centre is the translation and the orientation residual is
  `angle(R_arkit, R_fit R_colmap)`.

## Split (frozen before any residual)

Registered frames in time order, HELD-OUT = positions `p % 4 == 2`
(A 16, B 15), FIT = the rest (A 48, B 47). Offset 2 is the only offset that
never holds out the first or last registered frame in either capture; held-out
azimuth coverage is computed from ARKit centres only (A 11, B 10 of 12 sectors).

## Estimator

`similarity_fit(with_scale=True)` (deterministic Umeyama) on FIT centres; scale
> 0, proper rotation, no RANSAC, no outlier removal, no ICP, no sensor geometry.
Folds (each periodic offset), a contiguous-block stress test and the all-camera
placement are validation/diagnostics only and never alter the canonical
transform.

## Design-time knowledge disclosure

Known when the protocol was frozen: ARKit centres (split design), and the M10-07
evaluation's all-camera Umeyama placement (pose RMS 4.2 / 11.8 mm, median
rotation residual 0.46 / 0.62 deg, scale 0.0928 / 0.0849). No FIT-only
held-out residual and no metricized geometry had been computed.

## Validation evidence (never fitting evidence)

ARKit depth (held-out cameras, gross-contradiction check), the frozen
`scripts/m10_evaluate.py` on the metricized candidate (ARKIT_WORLD /
METRIC_PRIOR_ASSISTED) and the comparison with the M10-07 ROI metrics. ARKit
depth, L0 and L1 come from the same LiDAR sensor and are not independent.

Execution evidence is Git-ignored under `results/m11/m11-01/`; compact
evidence is tracked in `docs/m11-01-results/`.
