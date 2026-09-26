# MapAnything environment (M5)

この文書は MapAnything の隔離環境と API import を検証した記録である。
全画像の推論、VRAM 境界測定、再構成はこの Issue の対象外であり、実行していない。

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

The validated environment is outside the repository on the Linux filesystem:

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

## Upstream memory and export capabilities

At the pinned commit, the README's image-only inference API exposes
`memory_efficient_inference=True`, with `minibatch_size=None` selecting an
adaptive batch based on available GPU memory; setting `minibatch_size=1` is
documented as the lowest-memory option. The API also exposes automatic mixed
precision (`use_amp=True`) with `bf16`, `fp16`, or `fp32` dtype selection. The
upstream profiling entry point is `scripts/profile_memory_runtime.py`.
Upstream reports a 2000-view example on a 140 GB device; that is not a capacity
claim for this 12 GB GPU. None of these modes or view counts was profiled in
this CPU-only setup, so a later Issue must measure a small-view ladder before
choosing a run size.

The pinned source documents COLMAP export through
`scripts/demo_colmap.py` (the optional `[colmap]` extra includes LightGlue,
Open3D, and `pycolmap==3.10.0`), producing a self-contained COLMAP directory
with processed images and `cameras.bin`, `images.bin`, `points3D.bin`, and
`points.ply`. `--save_glb` additionally writes a GLB. The COLMAP-output demo
also exposes `--save_colmap` and `--save_glb`. These are upstream-supported
paths only; export was not executed here. Exact capability notes are in the
environment manifest.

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

No model checkpoint was downloaded and no full inference/reconstruction was
run. The next M5 issue may perform a precommitted, small-view VRAM profile
under the shared heavy-compute lock.
