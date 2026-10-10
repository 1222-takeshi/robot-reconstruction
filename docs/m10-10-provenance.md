# M10-10 provenance — ARKit pose + intrinsics + raw sceneDepth MapAnything Apache

Issue #144 (parent #126). Paired ablation of M10-09 (#142): the same pinned
MapAnything Apache model, isolated environment, RGB preprocessing, ARKit pose
and intrinsics inputs, inference and candidate construction, plus the **raw**
ARKit sceneDepth as a conditioning input. The evaluated geometry is always the
model output, never the ARKit depth points.

## Pins

Identical to M10-06/08/09 (`docs/m10-08-provenance.md`, `docs/m10-09-provenance.md`):
upstream `3d10cf7a…`, checkpoint revision `00f9c245…` SHA-256 `fa06c0fd…`,
DINOv2 `7764ea0f…`, environment `/home/mtake/.venvs/mapanything-m10-06`
(all 100 package versions re-checked at every run).

## Depth source semantics

- Source: `depth/raw/<frame>.f32`, ARKit `sceneDepth.depthMap`, little-endian
  float32 meters, row-major, top-left origin, 256×192, z-depth along the optical
  axis (`docs/iphone-capture.md`). Hash from the verified manifest, recomputed
  at every run. `smoothedSceneDepth` and confidence are never read.
- The frozen 32-view tiers of both captures contain no zero, negative or
  non-finite raw depth samples (preflight statistics); the invalid rule
  (non-finite or ≤0 → 0) is frozen anyway because one NaN would poison the
  whole view's normalisation in MapAnything.

## Source-level MapAnything semantics (pinned `3d10cf7a`)

Recorded with file/line references in the protocol (`source_audit`). The
points that change what the adapter must do:

- `depth_z` must be **(B,H,W)**. The `infer` docstring says (B,H,W,1) but that
  shape raises a RuntimeError (verified on CPU); the adapter supplies
  (1,392,518).
- `depth_z → depth_along_ray` is done inside `infer` from the supplied
  intrinsics (verified: factor √(x²+y²+1); 1.0 at the principal point, 1.3304 at the corners for the real K); the adapter passes z-depth.
- Depth is normalised by the mean of positive pixels; the log norm factor is
  encoded as a metric depth-scale feature only where `is_metric_scale` is True
  and `ignore_depth_scale_inputs` is False.
- Depth, ray, pose-rotation, pose-translation and pose-scale features are
  independent additive terms. Nothing else changes implicitly.

## Depth ↔ processed RGB alignment

Processed pixel centre → official K-transform coordinates (scale_final,
rescale margin, crop) → original RGB → ARKit depth coordinates (× 256/1920,
× 192/1440, M9 pixel centres) → nearest raw sample (floor). Validation, run
fail-closed per frame before inference and recorded in `preflight.json`:

1. the coordinate map equals an independent derivation (processed ray →
   M9 depth-resolution K) to 5e-14 depth px;
2. the sampled z equals the raw samples exactly;
3. the adapter's world points differ from the M9 backprojection
   (`m10_common.backproject`) of the same source samples by at most
   0.0039 × z laterally (precommitted bound 0.0040 = half diagonal of a depth
   pixel / minimum focal), i.e. the geometry stays within half a depth pixel.

Synthetic tests detect vertical flips, mirroring, a missing +0.5 pixel-centre
offset in the coordinate map, a wrong processed K, a mirrored sampler and
transposed dimensions through `validate_alignment`; the crop and generic-resize
comparisons are sanity checks. Range-along-ray pre-conversion is excluded by
construction: the adapter supplies the raw samples unchanged (tested) and the
pinned `infer` performs the only z→range conversion.

Known limits: the mapping follows the official isotropic K transform, which the
model rays assume, while PIL resampling is anisotropic (≤0.16 depth px, 45 of
518 columns, and 4 of 392 rows on exact boundaries at a 3.5e-6 px difference, pick a neighbouring depth pixel). The Gate3 coverage baseline, L0
and L1 derive from the same ARKit LiDAR sensor as the conditioning depth, so
they are not independent evidence for M10-10.

## Pre-inference evidence

- `docs/m10-10-results/paired-invariants.json`: the only CHANGED fields are
  `depth_z`, the two depth ignore flags and the resulting view key set.
- `docs/m10-10-results/preflight.json`: for all 64 canonical frames the
  processed RGB hash, the OpenCV poses and the ARKit/processed intrinsics are
  identical to the M10-09 run logs and saved inputs; per-frame depth
  provenance, validity and alignment statistics.

Execution evidence is Git-ignored under
`results/m10/mapanything-arkit-depth-m10-10/`.
