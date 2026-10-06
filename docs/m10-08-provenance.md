# M10-08 provenance — ARKit-pose-conditioned MapAnything Apache

Issue #140 (parent #126). Paired ablation of M10-06 (#136): the same pinned
MapAnything Apache model, isolated environment, preprocessing, inference and
candidate construction, plus frozen ARKit metric camera poses only.

## Pins (identical to M10-06)

- Upstream: `facebookresearch/map-anything` `3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9`,
  clean checkout `/home/mtake/src/map-anything-m10-06`.
- Checkpoint: `facebook/map-anything-apache` revision
  `00f9c245bbcb60522d1ed7f9e9d88462c6e3f38a`, `model.safetensors`
  4,914,062,480 bytes, SHA-256
  `fa06c0fdccefc5048e072c85935d5789b1e36b307f3859033c17f9dcb9fd5201`
  (re-hashed by the adapter at every run).
- DINOv2 architecture: `facebookresearch/dinov2`
  `7764ea0f912e53c92e82eb78a2a1631e92725fc8`, clean checkout
  `/home/mtake/src/dinov2-m10-06`, loaded through the M10-06 `LocalDinoHub`.
- Environment: `/home/mtake/.venvs/mapanything-m10-06`, Python 3.12.3,
  torch 2.14.0+cu130, torchvision 0.29.1+cu130, CUDA runtime 13.0,
  uniception 0.1.7. Pre-freeze check: all 100 package versions in
  `configs/m10-mapanything-environment-v1.json` match; manifest/lock hashes are
  frozen in the protocol and re-checked at every run. No upgrade or recreation.

## Source-level conditioning audit

Recorded in `configs/m10-08-mapanything-arkit-pose-v1.json` (`source_audit`)
with file/line references into the pinned checkout. Summary:

- `camera_poses` alone is valid (only view 0 must carry a pose when any view
  does); intrinsics/ray directions are required only with depth.
- Expected convention: OpenCV (RDF) camera-to-world, any world frame. The model
  re-expresses poses relative to view 0, normalises translations by their mean
  non-zero norm, and encodes the log norm factor only where
  `is_metric_scale=True` and pose scale is not ignored.
- M10-06 used all `ignore_*=True` (images-only mode). M10-08 sets
  `ignore_pose_inputs=False`, `ignore_pose_scale_inputs=False` and keeps
  calibration/depth/depth-scale ignored; ray/depth branches still receive zero,
  masked inputs.
- Output poses are predicted by the pose head in the view-0 frame
  (`CANDIDATE_LOCAL`). `metric_scaling_factor` is already applied to points,
  depth and camera translations; it is preserved as a diagnostic only.
- Scale class: `METRIC_PRIOR_ASSISTED` (metric information enters through the
  external ARKit translations).

## Pose input

`results/m10/datasets/<capture>/poses/poses.jsonl` `camera_transform`
(hash-checked against `configs/m10-frozen-inputs-v1.json`), the frozen 32-view
medium tier in ascending frame order, converted with
`T @ diag(1,-1,-1,1)` only. Capture A and B worlds are never mixed.

## Execution evidence

Execution evidence (smoke, canonical receipts, native outputs, evaluations,
blind sheets and private mapping) lives under
`results/m10/mapanything-arkit-pose-m10-08/` and is Git-ignored. Compact hashes
and metrics are tracked in `docs/m10-08-results/`.
