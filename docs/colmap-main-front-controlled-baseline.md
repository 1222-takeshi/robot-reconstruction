# main-front controlled incremental baseline（M3-02R）

Issue #41 establishes a controlled reference for future one-variable sparse-SfM ablations. It uses exactly the canonical 120 keep images, `SIMPLE_RADIAL`, a session-shared camera, GPU SIFT, exhaustive matching, and incremental mapping. No image, SIFT, matcher, camera, or mapper threshold was changed; dense reconstruction was not run.

## COLMAP 4.0.1 randomness controls

The installed COLMAP 4.0.1 (commit `17cb850`, CUDA build) help exposes these controls. Both clean runs explicitly used seed `20260921`.

- `--default_random_seed 20260921`
- `--TwoViewGeometry.random_seed 20260921`
- `--Mapper.random_seed 20260921`

`mapper -h` reports mapper's default as `-1`, the uncontrolled setting in the historical baseline. GPU SIFT, multithreading, solver execution, and floating-point order can still vary; a fixed seed does not promise bitwise equality.

## Controlled runs

Both runs use separate clean databases, staging directories, and sparse outputs under ignored `results/colmap/main-front/deterministic-v1/`.

| metric | run 1 | run 2 | delta (run2 - run1) |
| --- | ---: | ---: | ---: |
| registered unique images | 102/120 | 102/120 | 0 |
| models / sizes | 2 / 29, 73 | 2 / 29, 73 | 0 |
| feature / matching / mapper runtime s | 12.66 / 67.63 / 75.80 | 17.98 / 62.97 / 67.71 | 5.32 / -4.66 / -8.09 |

Model correspondence is by image membership. It is identical in both runs:

- 29-image model: `frame_000001`--`000027`, `000029`, `000036`.
- 73-image model: every canonical selected frame from `frame_000045` through `000117`.
- registered union: exactly the above 102 images.
- unregistered selected images (18): `000031`--`000035`, `000037`--`000044`, `000118`--`000122`.

| membership model | metric | run 1 | run 2 | delta |
| --- | --- | ---: | ---: | ---: |
| 29 images | points / observations | 4,749 / 17,321 | 4,748 / 17,332 | -1 / +11 |
| 29 images | track / reprojection px | 3.647294 / 1.069756 | 3.650379 / 1.072561 | +0.003085 / +0.002805 |
| 29 images | focal px / radial k | 3342.986166 / 0.058855866 | 3347.515313 / 0.060719464 | +4.529147 / +0.001863598 |
| 73 images | points / observations | 10,551 / 36,038 | 8,734 / 29,646 | -1,817 / -6,392 |
| 73 images | track / reprojection px | 3.415600 / 1.121222 | 3.394321 / 1.119516 | -0.021279 / -0.001706 |
| 73 images | focal px / radial k | 3350.473700 / -0.017033052 | 3289.800949 / -0.025787689 | -60.672751 / -0.008754637 |

All cameras are `SIMPLE_RADIAL`, 2160×3840, principal point `(1080, 1920)`.

## Reproducibility conclusion

Under the tested environment only—same machine, RTX 4070 SUPER, COLMAP 4.0.1 build, canonical 120 images, configuration, and explicit seed `20260921`—the result is:

- bitwise deterministic: **no**.
- numerically deterministic: **no**; the measured differences include 1,817 points, 6,392 observations, 60.672751 px focal length, and 0.008754637 radial k.
- structurally reproducible: **yes**; registered/unregistered sets, model count, partition, and membership match.

## Historical and future baseline policy

The original result remains a **historical non-controlled observation**: 96/120 registered, 3 models 29 / 56 / 31, largest 56. The controlled structural baseline is 102/120, 2 models 29 / 73, largest 73, seed `20260921`. This is not an algorithm improvement and must not be attributed solely to seed.

Future one-variable main-front ablations should use canonical 120 images, seed `20260921`, exhaustive matching, incremental mapper, `SIMPLE_RADIAL`, shared intrinsics, and the same COLMAP 4.0.1 environment. Primary metrics are registered membership, coverage, model count, model partition, and largest coherent model. Point/observation counts, intrinsics, reprojection, and track statistics are secondary/noisy. Numeric-only changes are not improvements; structural changes should be repeated before strong causal claims.

`scripts.run_colmap_sparse` now defaults `--random-seed` to `20260921`, propagating it to the common command seed, two-view geometry seed, and mapper seed, and records it in `run-summary.json`. Future controlled runs must retain that default or explicitly pass `--random-seed 20260921`.

```bash
.venv-m3-02/bin/python -m scripts.run_colmap_sparse \
  --session-dir datasets/prepared/main-front/photogrammetry-v1 \
  --selection configs/selections/main-front-v1.json \
  --result-dir results/colmap/main-front/<new-output> \
  --colmap "$HOME/.local/opt/colmap-4.0.1/install/bin/colmap" \
  --random-seed 20260921
```

## Validation

Both ignored outputs remain present. Their staging was checked against the canonical keep set. SHA-256 comparisons confirmed that `sparse-v1`, `global-v1`, `sequential-v1`, `bridge-frame30-v1`, canonical selection, and prepared images were unchanged.
