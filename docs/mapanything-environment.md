# MapAnything environment (M5)

この文書は既存 CPU 参照環境と、その後作成した隔離 GPU 環境の両方を記録する。
CPU 環境では推論・VRAM profiling・再構成を行っていない。GPU 環境では後続節に
記載した小規模 smoke、有限の VRAM profile、16画像 subset reconstruction を実施した。

## Upstream provenance

- repository: `facebookresearch/map-anything`
- source commit: `3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9`
- package version: `1.1.4`
- code license: Apache-2.0 (`LICENSE`)
- Python requirement: `>=3.10`
- PyTorch/CUDA: upstream does not pin either; they are selected by the host

The upstream repository provides two released checkpoint choices with different
terms. `facebook/map-anything` is CC-BY-NC-4.0, while
`facebook/map-anything-apache` is Apache-2.0. The checkpoint choice must be
recorded separately before any later reconstruction use; code Apache-2.0 does
not make both checkpoints interchangeable for commercial use.

## Isolated environment

The CPU reference environment is outside the repository on the Linux filesystem:

```text
/home/mtake/.venvs/mapanything-1.1.4
```

It was created with Python 3.12.3 and installed with an editable checkout of
the exact upstream commit. The smoke environment uses CPU-only
`torch==2.14.0+cpu` and `torchvision==0.29.0+cpu`; the host did not expose
`nvidia-smi` or `nvcc` during this setup. This is an import/API validation,
not a GPU capability result for a future CUDA environment.

Recreate the environment without modifying project inputs:

```bash
set -euo pipefail
ENV_DIR=/home/mtake/.venvs/mapanything-1.1.4
SOURCE_DIR=/home/mtake/src/map-anything

uv venv --python python3.12 "$ENV_DIR"
uv pip install --python "$ENV_DIR/bin/python" \
  --index-url https://download.pytorch.org/whl/cpu torch torchvision
uv pip install --python "$ENV_DIR/bin/python" -e "$SOURCE_DIR"
```

The upstream `pyproject.toml` leaves PyTorch and CUDA selection to the user.
For a later GPU lane, install a compatible CUDA-enabled PyTorch build in a
separate environment; do not alter the M3 COLMAP environment.

## CUDA-enabled environment

The CPU environment above is preserved as a reproducibility reference. A
separate GPU environment was created after WSL GPU passthrough was verified:

```text
/home/mtake/.venvs/mapanything-1.1.4-gpu
```

It uses Python 3.12.3 with the official PyTorch cu130 index:

```text
torch==2.14.0+cu130
torchvision==0.29.0+cu130
```

This is the upstream-compatible CUDA-enabled pairing used for this lane;
PyTorch/CUDA are not pinned by MapAnything itself. The host driver reports
CUDA compatibility 13.2, but no CUDA 13.2 toolkit or Linux NVIDIA driver was
installed. The environment validates against the WSL-provided driver and
reports:

```text
GPU: NVIDIA GeForce RTX 4070 SUPER
VRAM: 12282 MiB
torch.version.cuda: 13.0
torch.cuda.is_available(): True
driver: 596.21
```

MapAnything imports and the upstream
`scripts/profile_memory_runtime.py --help` CLI check passed. The exact GPU
environment values are recorded in `configs/mapanything-gpu-environment.json`.

## Upstream memory and export capabilities

At the pinned commit, the README's image-only inference API exposes
`memory_efficient_inference=True`, with `minibatch_size=None` selecting an
adaptive batch based on available GPU memory; setting `minibatch_size=1` is
documented as the lowest-memory option. The API also exposes automatic mixed
precision (`use_amp=True`) with `bf16`, `fp16`, or `fp32` dtype selection. The
upstream profiling entry point is `scripts/profile_memory_runtime.py`.
Upstream reports a 2000-view example on a 140 GB device; that is not a capacity
claim for this 12 GB GPU.

The pinned source documents COLMAP export through
`scripts/demo_colmap.py` (the optional `[colmap]` extra includes LightGlue,
Open3D, and `pycolmap==3.10.0`), producing a self-contained COLMAP directory
with processed images and `cameras.bin`, `images.bin`, `points3D.bin`, and
`points.ply`. `--save_glb` additionally writes a GLB. The COLMAP-output demo
also exposes `--save_colmap` and `--save_glb`. The export path was exercised in
the GPU subset candidate below.

## API smoke validation

The following checks the public imports used by the upstream image-only quick
start, without downloading a checkpoint or processing images:

```bash
/home/mtake/.venvs/mapanything-1.1.4/bin/python - <<'PY'
import torch
from mapanything.models import MapAnything
from mapanything.utils.image import load_images

print(torch.__version__)
print(torch.cuda.is_available())
print(MapAnything.__module__)
print(load_images.__module__)
PY
```

Observed output:

```text
2.14.0+cpu
False
mapanything.models.mapanything.model
mapanything.utils.image
```

This historical CPU-only smoke did not download a checkpoint and did not run
inference or reconstruction. It remains preserved as a reproducibility
reference.

## GPU smoke, VRAM profile, and subset candidate

One two-image smoke inference (frames at 22s and 42s) passed using the Apache
checkpoint, memory-efficient mode, minibatch 1, and bf16. It exported a GLB;
sampled total GPU use peaked at 6051 MiB and elapsed time was 13.71s. The smoke
was evaluated with M7 as an execution check only, not as a candidate result.

Exactly one precommitted profiling ladder was run with the upstream profiler:
`[2, 4, 8, 16, 32, 64, 125]`, one warmup and one timed iteration, bf16. The
memory-efficient path succeeded through 32 views (10.39 GiB reported model
memory); 64 views hit a CUDA caching-allocator internal assertion. The default
path failed at 8 views with a CUDA driver resource error. No retries were
added. We selected 16 views rather than the highest successful rung to retain
headroom. Peak sampled total VRAM during profiling was 11963 MiB.

The fixed chronological 16-view subset completed MapAnything inference and
COLMAP/GLB export after installing only the upstream optional COLMAP
dependencies `open3d-cpu==0.19.0` and `pycolmap==3.10.0` in the isolated GPU
environment. The initial two attempts reached export but failed because these
optional dependencies were missing; the precommitted final remediation run
completed. No PyTorch or NumPy replacement was needed. The candidate used
16/125 inputs, registered all 16, and produced 243,864 sparse points,
1,621,019 observations, a GLB with 2,161,096 vertices and 4,181,078 faces,
and COLMAP sparse binaries. The GLB is 84,764,792 bytes (SHA-256
`28cfffa43ee59c5f90190992ee82ca6cb7e5110757fe8b789e88533ecc2b38c1`). Runtime
was 26.17s and sampled total VRAM peaked at 6616 MiB. The scale-free report is
an ignored artifact at
`results/mapanything/main-front/gpu-run-v1/m7-candidate-16-report.json`.

M7 reports a 1–99 percentile point-cloud extent diagonal of 14.542 arbitrary
reconstruction units and a full-bounds diagonal of 17.284. Mesh connected
components were not computed, and the mesh was not manually inspected. The
candidate is `metric-validation-pending`, not internally accepted or
Fusion-eligible: physical scale, geometric ground truth, and CAD dimensions
are unavailable, and no metric-accuracy claim is made.

The exact checkpoint/input/output provenance and M7 summary are in the
environment manifest. Generated images, checkpoints, logs, GLB, COLMAP files,
and reports remain ignored under `results/`.
