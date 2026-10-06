# M10-09 provenance — ARKit pose + ARKit intrinsics MapAnything Apache

Issue #142 (parent #126). Paired ablation of M10-08 (#140): the same pinned
MapAnything Apache model, isolated environment, RGB preprocessing, ARKit pose
inputs, inference and candidate construction, plus frozen ARKit intrinsics.
No depth, LiDAR, external rays or scale fitting.

## Pins

Identical to M10-06/M10-08 (see `docs/m10-08-provenance.md`): upstream
`3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9`, checkpoint revision
`00f9c245bbcb60522d1ed7f9e9d88462c6e3f38a` SHA-256 `fa06c0fd…`, DINOv2
`7764ea0f…`, environment `/home/mtake/.venvs/mapanything-m10-06` (manifest and
lock hashes frozen; all 100 package versions re-checked at every run).

## Intrinsics source and transform

- Source: the `camera_intrinsics` of the same `poses.jsonl` record (same
  `frame_index`) that supplies `camera_transform`; the file hash is frozen.
- Canonical convention: K in pixels of the stored 1920×1440 landscape JPEG, same
  sensor orientation as the pose; M9 pixel centres at (col+0.5, row+0.5)
  (`docs/iphone-capture.md`).
- OpenCV conversion: `cx-0.5, cy-0.5` (as in M10-02 `open3d_camera`).
- Network K: the pinned official
  `mapanything.utils.cropping.crop_resize_if_necessary(image, (518,392), intrinsics=K_cv)`.
  The adapter also reproduces its math in numpy and fails closed unless the two
  agree within 1e-9 and the returned RGB is pixel-identical to the M10-08
  no-intrinsics path.
- Official semantics: isotropic `scale_final = max(518/1920, 392/1440) + 1e-8`,
  resize to `floor(size·scale_final)` = 522×392, centred rescale margin, then a
  crop at (left=2, top=0). The official K therefore differs from the actual PIL
  resampling (x factor 522/1920) by at most ~0.33 px at the left/right edges.
  The official transform is used unchanged.

## Pre-inference evidence

- `docs/m10-09-results/paired-invariants.json`: the only CHANGED fields are
  calibration consumption (`ignore_calibration_inputs`), `intrinsics` and the
  resulting view key set.
- `docs/m10-09-results/preflight.json`: for all 64 canonical frames, the
  processed RGB is pixel-identical with and without intrinsics and
  tensor-identical to the M10-08 path (recomputed with the hash-unchanged frozen M10-06/M10-08 code, because M10-08 run logs did not record an RGB hash). Pose inputs equal the M10-08 saved inputs
  byte for byte. Per-frame original K, processed K and transform metadata are
  recorded. The boolean fields are written only after the fail-closed checks pass.
- `docs/m10-09-results/orientation-consistency.json`: the RGB, pose and K
  orientations agree. This uses M10-08's learned intrinsics as read-only
  evidence: its principal point agrees with the ARKit principal point within
  about 1–3 px, while its focal length is about 13–14 % larger.

Execution evidence is Git-ignored under
`results/m10/mapanything-arkit-intrinsics-m10-09/`.
