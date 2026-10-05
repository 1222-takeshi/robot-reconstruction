# M10-05 confirmatory protocol provenance

Issue #134 / Parent #126。#133 はPartial pilot、scientific Outcome未判定。
全#133出力はNON-CANONICAL。Pilot branch `m10-04-da3-base` は未マージで保持。
新たな32-view A/B primary+rerunだけをcanonicalとする。

## Scientific decision provenance

Scientific choicesは#133の推論前protocolとofficial pinned sourceに由来する。
Pilot A geometryを参照してpreprocessing/filter/tolerance/view/thresholdを選んでいない。
32 viewsはfirst64 hardware failureの11,927 MiBと32成功の10,706 MiBに基づく
Roadmapの事前決定。second64はexcluded deviationであり、設計根拠に使用しない。
Profilingなし。Frozen M10 medium membershipをprotocol内にも保存する。

コード上の修正はcanonical inference前に行う。Official safetensors alias-aware load、
optional sky属性対応、candidate schemaの必須hash、failure evidenceの追記保存、
native output preservation、timestamp/adapter/source hashを記録する。
Point filteringとpose/depth semanticsはofficial sourceを合成データで検証する。
Protocol、adapter、tests、environment manifestをcommitしてからcanonical inferenceする。

## Pinned source references

Base URL: https://github.com/ByteDance-Seed/depth-anything-3/blob/3d835ec1a5802d64a8b8b15f817a1ab54809bfe4/

- `src/depth_anything_3/api.py:48-95`: architecture/loading。HF Hub2.1.1
  PyTorchModelHubMixin `_load_as_safetensor` uses `safetensors.torch.load_model`。
  Shared aliases in `model/dualdpt.py:130-152` are correctly handled;
  strict=True guard reports zero truly missing/unexpected keys on verified checkpoint.
- `api.py:100-131`: official bf16 autocast when GPU supports it。
- `api.py:133-219,349-351`: RGB-only omitted extrinsics/intrinsics; no sensor-pose alignment。
- `configs/da3-base.yaml:1-45`: vitb/DualDPT/camera decoder, no metric nested branch。
- `model/da3.py:211-226`: use_ray_pose=False deletes ray/ray_conf; stores inverse(c2w) as W2C。
- `model/dinov2/vision_transformer.py:314-345`: saddle_balanced selected reference,
  restore input ordering。Selector wrapper only records index and returns unmodified result。
- `utils/io/input_processor.py:298-334,365-383`: RGB/ImageNet normalization,
  upper_bound_resize longest side504, INTER_AREA downscale, patch14 divisible。
  Input1920x1440 -> HxW378x504, no crop/pad。
- `utils/io/output_processor.py:40-82`: float32 native depth/conf/poses/intrinsics,
  is_metric default0。Rays/points not exposed in this frozen decoder lane。
- `utils/export/glb.py:36-50,116-130,210-268`: confidence clamp(1.05,p40,p90),
  optional sky_mask only, integer pixel K inverse, positive z depth, inverse W2C;
  finite point filtering。No random display point cap or glTF/median alignment in candidate。

## Environment / license

WSL2 Ubuntu24.04 / RTX4070SUPER12GB、isolated `~/.venvs/da3-base`。
Python3.12.3、torch2.14.0+cu130、torchvision0.29.1+cu130、numpy1.26.4。
Full pip snapshot: `configs/m10-da3-base-requirements.txt`。
`addict` is upstream undeclared runtime dependency, pinned2.4.0 in snapshot。
xformers0.0.35 emits binary compatibility warning; pinned DA3 attention uses torch SDPA
(`model/dinov2/layers/attention.py:59-67`) on this path。
Optional gsplat is not installed; no Gaussian rendering is requested。

Official code/LICENSE and HF DA3-BASE model card: Apache-2.0。
Official HF repo revision `f4a6c9b3c95e41c82048423d3493a81ec3fa810e`,
`model.safetensors`,541518028 bytes,SHA256
`e01067dc1659613083d9145a9a2547ccdbe6ccbbf83c4fe7b3e8a4e2bdae78b5`。
New run verifies checkpoint before every inference。No mirrors/model alternates。
Commercial relevance is separate from reconstruction gates; product dependency/license
due diligence and CAD/metrology quality are not established by this experiment。

## Evaluation / review

Candidate scale=ARBITRARY_SCALE、frame=CANDIDATE_LOCAL。
Evaluator alone uses camera-centre Umeyama placement, with candidate unchanged。
Frozen ROI/L0 baseline/evaluator identity hashed in protocol。
Blind review includes DA3 plus full L0/L1 for each capture, ten deterministic views/slices,
anonymous mapping withheld until verdict freeze。Rerun gate decisions must match。
Numerical fallback robust scene scale is median positive native z-depth; relative p99
uses denominator max(abs(primary),1e-6)。Rotations use relative rotation angle。
Byte identity of geometry permits same frozen blind labels for primary/rerun。

## PR size

One PR is retained: protocol/adapter/tests/compact evidence form one scientific unit。
Dependency snapshot and compact generated evidence inflate count mechanically。
No unrelated cleanup or pilot-code merge。#133 evidence stays on historical branch。

## 目的

Protocol-deviated pilotとcanonical bake-offを分離し、DA3-BASEがfixed model-free
metric baselineに対して有用なrobot geometryを生成するかを事後調整なく検証する。
