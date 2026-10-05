# M10-06 MapAnything Apache provenance / precommit

## 目的

#136 は RGB-only MapAnything Apache の geometry と model-predicted native metric
scale を同じ凍結 M10 baseline に対して評価する。旧 M5 結果を選択根拠としない。

## Official identities

- Code: facebookresearch/map-anything, 1.1.4,
  `3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9`
- Model: facebook/map-anything-apache,
  `00f9c245bbcb60522d1ed7f9e9d88462c6e3f38a`
- Checkpoint: model.safetensors, 4,914,062,480 bytes,
  `fa06c0fdccefc5048e072c85935d5789b1e36b307f3859033c17f9dcb9fd5201`
- Official config.json SHA-256:
  `65701d09d99ed37a21d295f0d138978b3d584ab3bccdbcb4a2853da212b676c5`
- DINOv2 architecture: facebookresearch/dinov2,
  `7764ea0f912e53c92e82eb78a2a1631e92725fc8`
- New detached source trees: /home/mtake/src/map-anything-m10-06 and
  /home/mtake/src/dinov2-m10-06. Neither historical source/environment modified.
- DINOv2: all 203 tracked files match historical torch.hub cache bytes.
  Canonical loading uses verified local source, never floating remote torch.hub.
  Module: hubconf.py:dinov2_vitg14 / dinov2.models.vision_transformer.

## Source-level semantics

Pinned MapAnything model.py L1750–1805 applies learned positive scale once to
pts3d, pts3d_cam, depth_along_ray and cam_trans. Returned points are already
metric-scaled. Classification: METRIC_NATIVE / CANDIDATE_LOCAL. This is not
sensor-native scale, metrology, or CAD dimensional validation.

geometry.py L855–906 computes world = R * (ray * depth) + t; camera pose is
OpenCV c2w, quaternion xyzw. M10 poses use c2w @ diag(1,-1,-1,1), leaving world
points unchanged. No inverse, first-camera rebase, external scale correction.
Existing evaluator uses rigid Kabsch; scale-free fit is Gate2 diagnostic only.

image.py L147–340: official fixed_mapping518, patch14, stride1, dinov2
normalization, list order retained. For 1920x1440: Lanczos522x392, crop left2
to518x392, tensor HW392x518. No robot-specific crop or padding.

inference.py L410–514: non-ambiguous mask >0.5 and edge mask. Edge rejection is
depth_edges AND normal_edges. Confidence filtering remains inactive. Candidate
points = combined mask AND finite native pts3d. No ROI/custom background mask.

model.py L1384–1532: efficient strategy splits dense/pose heads, not shared
multi-view backbone. minibatch1 fixed. AMP bf16 with internal fp32 heads;
actual tensor dtypes recorded. No comparison with non-efficient mode.

## Environment creation commands

```bash
python3 -m venv /home/mtake/.venvs/mapanything-m10-06
/home/mtake/.venvs/mapanything-m10-06/bin/python -m pip install --upgrade pip
/home/mtake/.venvs/mapanything-m10-06/bin/python -m pip install torch==2.14.0 torchvision==0.29.1 --index-url https://download.pytorch.org/whl/cu130
git clone https://github.com/facebookresearch/map-anything.git /home/mtake/src/map-anything-m10-06
git -C /home/mtake/src/map-anything-m10-06 checkout --detach 3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9
/home/mtake/.venvs/mapanything-m10-06/bin/python -m pip install -e /home/mtake/src/map-anything-m10-06
git clone https://github.com/facebookresearch/dinov2.git /home/mtake/src/dinov2-m10-06
git -C /home/mtake/src/dinov2-m10-06 checkout --detach 7764ea0f912e53c92e82eb78a2a1631e92725fc8
/home/mtake/.venvs/mapanything-m10-06/bin/python -m pip check
```

Download model.safetensors and config.json ONLY through hf_hub_download with
official repo and exact revision into
/home/mtake/.cache/huggingface/mapanything-m10-06. Checkpoint actual size/hash
verified PASS before any profiling. No checkpoint tracked in Git.

Version lock: configs/m10-mapanything-requirements.txt.
Environment/license metadata: configs/m10-mapanything-environment-v1.json.
Python3.12.3, torch2.14.0+cu130, torchvision0.29.1+cu130, CUDA13.0,
numpy2.5.2, uniception0.1.7. CUDA/bf16 import preflight PASS; not an inference.
CPU-only strict checkpoint loading via the pinned local DINOv2 source passed:
scene representation raydirs+depth+pose+confidence+mask, 1,228,491,222 parameters.
No model forward or capture geometry was computed by this loading check.

Code/model/DINOv2 Apache-2.0. Runtime license review remains separate:
metadata summaries are not a complete product-distribution legal review.
plyfile GPLv3, certifi MPL2.0, NVIDIA wheel proprietary terms and all transitives
must be considered before commercial deployment. No product-safe claim.

## Protocol integrity

All scientific choices are in configs/m10-06-mapanything-apache-v1.json, to be
committed before first profiling. Profiling emits only resource/status and
provenance, discards dense predictions, and cannot export candidate geometry.
Ledger order: smallA, smallB, mediumA, mediumB, largeA, largeB. First stop is
terminal; each attempt has durable exclusive reservation and immutable final
evidence. Selection consumes saved SUCCESS records for BOTH captures.

Canonical executions are separate primary/rerun for A and B. Frozen evaluator,
baseline, ROI, gates, anonymous deterministic views unchanged. B L0 caveat
retained. No sensor inputs, no tuning, no A/B alignment/fusion.

Known unrelated historical test: results/mapanything/robot-mask-annotation-v1/
test_mask_annotation.py:220 (expected complete_unreviewed vs incomplete) is
outside this PR. It must not be represented as this PR's regression.
