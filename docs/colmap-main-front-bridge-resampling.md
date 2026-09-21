# main-front bridge-frame resampling（M3-02T）

Issue #53 tested only the 16.0--17.0 s missing temporal bridge hypothesis, without changing canonical selection or reconstruction parameters. Candidates were extracted from the original `IMG_2077.MOV` with the established orientation, HDR-to-8-bit, metadata-stripping, and `0:v:0` pipeline. Output is ignored under `results/colmap/main-front/bridge-resampling-v1/`.

## Candidate search and bridge diagnostics

The window was 16.0 s <= t < 17.0 s at 10 fps: 10 candidates. Objective sharpness was used as screening only. The only candidate with geometrically verified correspondences to both canonical sides was `frame_000010_t000016_900000.jpg` (16.9 s).

| pair | raw matches | verified inliers | configuration |
| --- | ---: | ---: | ---: |
| frame 29 ↔ 16.9 s | 42 | 19 | 3 |
| 16.9 s ↔ frame 31 | 57 | 30 | 3 |

All other candidates lacked verified geometry to frame 31. The 16.9 s candidate was selected alone because it was the sole two-sided result; no canonical configuration was changed.

All candidates are 2160×3840; sharpness is grayscale Laplacian screening (no accept/reject threshold), and nearest canonical frames are 16.0 s frame 29 and 17.0 s frame 31. Values are `29 raw/verified/config ; 31 raw/verified/config`:

| t | sharpness | geometry |
| ---: | ---: | --- |
| 16.0 | 97.4 | 164/119/3 ; 0/0/none |
| 16.1 | 96.2 | 238/191/3 ; 18/0/none |
| 16.2 | 127.1 | 1935/1935/6 ; 26/0/none |
| 16.3 | 118.1 | 383/318/3 ; 24/0/none |
| 16.4 | 134.7 | 236/184/3 ; 23/0/none |
| 16.5 | 129.2 | 231/179/3 ; 32/0/none |
| 16.6 | 113.6 | 254/202/3 ; 31/0/none |
| 16.7 | 100.3 | 139/108/3 ; 23/0/none |
| 16.8 | 75.8 | 55/29/3 ; 35/0/none |
| 16.9 | 76.1 | 42/19/3 ; 57/30/3 |

## Controlled ablation

The only primary ablation used canonical 120 images plus the 16.9 s candidate (121 input), fixed seed `20260921`, GPU SIFT exhaustive matching, incremental mapper, `SIMPLE_RADIAL`, shared intrinsics, and the same COLMAP 4.0.1 environment.

| metric | controlled reference | candidate ablation |
| --- | --- | --- |
| input | 120 | 121 |
| registered unique images | 102/120 | 99/121 |
| per-model registered counts | 29 / 73 | 70 / 16 / 29 |
| candidate registered | n/a | no |

Unique registered images are 99: the 16-image model is fully contained in the 29-image model (`000001`--`000016`), so these are overlapping reconstructions, not an exclusive three-way partition. The 70-image later model is separate; the controlled 29/73 regions did not become coherent. The candidate did not register and model count increased from 2 to 3. Secondary model metrics are 70: 9,081 points/31,479 observations/3.466468/1.090635 px; 16: 3,164/11,738/3.709861/1.015538 px; 29: 4,740/17,306/3.651055/1.069543 px. Runtime was feature 14.77 s, matching 66.78 s, mapper 59.31 s. No second run was required.

Commands used all three fixed seeds (`--default_random_seed`, `--TwoViewGeometry.random_seed`, `--Mapper.random_seed` = `20260921`), baseline GPU SIFT/exhaustive/mapper options, and a staging set of canonical 120 symlinks plus only `frame_000010_t000016_900000.jpg`.

## Outcome

**C**: local verified bridge geometry exists but does not materially improve global sparse reconstruction. Pairwise verified geometry alone was insufficient to create a usable incremental-SfM bridge. The 99/121 versus 102/120 result is not treated as precise numeric causal degradation; the structural observations are the extra model, non-registration of the candidate, and lack of partition merger.

## Validation

The original video, canonical selection, controlled baseline, sparse-v1, global-v1, sequential-v1, bridge-frame30-v1, raw data, and prepared data were not written. Candidate and ablation outputs are ignored. No backside data, frame 28, frame 30, alternate matcher/camera/SIFT/mapper setting, global mapper, or dense reconstruction was used.
