# M11-02 provenance — compare metricized COLMAP with ARKit depth/TSDF and freeze a hybrid policy

Issue #149 (parent #146). M11-02 measures where the metricized COLMAP geometry
(M11-01, ARKIT_WORLD / METRIC_PRIOR_ASSISTED) and the LiDAR-derived geometry
agree, disagree or complement each other, and freezes a hybrid-geometry policy
**before** any fusion. Nothing is fused, meshed, filtered or rewritten.

## Inputs (pinned by sha256 in the protocol)

- M11-01 attempt-2 primary outputs (metricized poses, dense geometry, candidate)
  and the M11-01 FIT/HELD-OUT split (A 48/16, B 47/15).
- ARKit raw depth and raw confidence of every view (manifest hash-checked), poses,
  intrinsics and the frozen ROI.
- Supplementary only: M10-02 L0 (raw LiDAR cloud) and L1 (TSDF mesh vertices).

## Procedure (frozen)

1. `derive` reads FIT views only and writes `configs/m11-02-hybrid-policy-v1.json`
   once (one-shot); the file is committed before any HELD-OUT view is read.
2. `validate` requires the policy to equal the committed file and a clean
   worktree, then reads HELD-OUT views and measures only the stability of the
   classification under the frozen tau, trust table and rules, and computes the
   outcome from the frozen conditions.
3. `reproduce` recomputes both steps and requires byte equality (policy,
   validation, saved policy hash and the decision recomputed from the evidence).
4. `supplementary` compares the whole geometries with L0/L1 descriptively; it is
   never used for the derivation, the stability check or the outcome.

## Independence

ARKit raw depth, L0 and L1 share the LiDAR sensor. The metricized COLMAP geometry
was built from all images (including the HELD-OUT views) and shares the ARKit
trajectory anchor; HELD-OUT stability therefore measures view-sampling stability
of the comparison, not generalisation to unseen data.

Execution evidence is Git-ignored under `results/m11/m11-02/`; compact evidence
is tracked in `docs/m11-02-results/`.
