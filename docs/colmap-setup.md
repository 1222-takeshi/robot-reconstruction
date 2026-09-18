# COLMAP environment

COLMAP is the classical SfM/MVS baseline. This setup establishes the tool only;
it does not run a reconstruction. Later experiments must use the independently
selected `main-front` (120 frames) and `backside` (39 frames) inputs.

## Recorded environment

- COLMAP: `4.0.1`, source tag `4.0.1`, commit
  `17cb850372452b8a662ab26173c390ee612a970d`
- CUDA toolkit: `12.6.3` (compiler `12.6.85`)
- GPU architecture: `89` (RTX 4070 SUPER)
- Environment manager: micromamba `2.9.0`
- Install prefix: `$HOME/.local/opt/colmap-4.0.1/install`

Ubuntu's repository package is intentionally not used: COLMAP documents that
default Linux distribution packages do not include CUDA support. The local
micromamba environment avoids changes to the WSL NVIDIA driver and to project
Python environments.

## Build

Install micromamba under `$HOME/.local/bin` by following its official install
instructions. The following commands create a user-local environment; they do
not install a Linux NVIDIA driver.

```bash
micromamba --version  # Expected: 2.9.0
export MAMBA_ROOT_PREFIX="$HOME/.local/share/micromamba"
export COLMAP_PREFIX="$HOME/.local/opt/colmap-4.0.1"
export COLMAP_SOURCE="$HOME/.local/src/colmap-4.0.1"
export COLMAP_BUILD="$HOME/.local/build/colmap-4.0.1"

micromamba create -y -p "$COLMAP_PREFIX" --file configs/colmap-environment.yml \
  --strict-channel-priority
git init "$COLMAP_SOURCE"
git -C "$COLMAP_SOURCE" remote add origin https://github.com/colmap/colmap.git
git -C "$COLMAP_SOURCE" fetch --depth 1 origin 17cb850372452b8a662ab26173c390ee612a970d
git -C "$COLMAP_SOURCE" checkout --detach FETCH_HEAD
test "$(git -C "$COLMAP_SOURCE" rev-parse HEAD)" = \
  "17cb850372452b8a662ab26173c390ee612a970d"
micromamba run -p "$COLMAP_PREFIX" env \
  CMAKE_PREFIX_PATH="$COLMAP_PREFIX" \
  CUDAToolkit_ROOT="$COLMAP_PREFIX" \
  "$COLMAP_PREFIX/bin/cmake" -S "$COLMAP_SOURCE" -B "$COLMAP_BUILD" -GNinja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX="$COLMAP_PREFIX/install" \
  -DCMAKE_CUDA_ARCHITECTURES=89 \
  -DFETCH_BOOST=OFF
micromamba run -p "$COLMAP_PREFIX" "$COLMAP_PREFIX/bin/cmake" \
  --build "$COLMAP_BUILD" --parallel 4 --target install
```

Use a lower `--parallel` value if the host has less available memory. Do not use
`cuda`, `cuda-drivers`, `nvidia-driver*`, or NVIDIA driver installers in WSL;
the Windows host supplies the GPU driver.

## Diagnostics and smoke test

`colmap help` is the version query in COLMAP 4.0.1. It reports both the source
commit and whether the binary was built with CUDA.

```bash
export MAMBA_ROOT_PREFIX="$HOME/.local/share/micromamba"
export COLMAP_PREFIX="$HOME/.local/opt/colmap-4.0.1"
COLMAP="$COLMAP_PREFIX/install/bin/colmap"

micromamba run -p "$COLMAP_PREFIX" "$COLMAP" help
smoke_root=$(mktemp -d /tmp/colmap-smoke.XXXXXX)
mkdir "$smoke_root/images" "$smoke_root/database"
micromamba run -p "$COLMAP_PREFIX" ffmpeg -hide_banner -loglevel error \
  -f lavfi -i color=c=gray:s=64x64:d=0.1 -frames:v 1 "$smoke_root/images/smoke.jpg"
micromamba run -p "$COLMAP_PREFIX" "$COLMAP" feature_extractor \
  --database_path "$smoke_root/database/database.db" \
  --image_path "$smoke_root/images" \
  --ImageReader.single_camera 1 \
  --FeatureExtraction.use_gpu 1 \
  --SiftExtraction.max_num_features 128
test -s "$smoke_root/database/database.db"
```

The smoke test is successful when all commands exit with status 0, the database
file is non-empty, and COLMAP reports `Creating SIFT GPU feature extractor`. It
uses one generated 64-by-64 image and must not be replaced with robot data.
Keep its database outside the image directory so SQLite files are not scanned
as images.
