# main-front bridge-frame resampling（M3-02T）

Issue #53 tested only the 16.0--17.0 s missing temporal bridge hypothesis, without changing canonical selection or reconstruction parameters. Candidates were extracted from the original `IMG_2077.MOV` with the established orientation, HDR-to-8-bit, metadata-stripping, and `0:v:0` pipeline. Output is ignored under `results/colmap/main-front/bridge-resampling-v1/`.

## Candidate search and bridge diagnostics

The window was 16.0 s <= t < 17.0 s at 10 fps: 10 candidates. Objective sharpness was used as screening only. The only candidate with geometrically verified correspondences to both canonical sides was `frame_000010_t000016_900000.jpg` (16.9 s).

| pair | raw matches | verified inliers | configuration |
| --- | ---: | ---: | ---: |
| frame 29 ↔ 16.9 s | 42 | 19 | 3 |
| 16.9 s ↔ frame 31 | 57 | 30 | 3 |

All other candidates lacked verified geometry to frame 31. The 16.9 s candidate was selected alone because it was the sole two-sided result; no canonical configuration was changed.

## Controlled ablation

The only primary ablation used canonical 120 images plus the 16.9 s candidate (121 input), fixed seed `20260921`, GPU SIFT exhaustive matching, incremental mapper, `SIMPLE_RADIAL`, shared intrinsics, and the same COLMAP 4.0.1 environment.

| metric | controlled reference | candidate ablation |
| --- | --- | --- |
| input | 120 | 121 |
| registered unique images | 102/120 | 99/121 |
| model partition | 29 / 73 | 70 / 16 / 29 |
| candidate registered | n/a | no |

The candidate did not register, the controlled 29/73 partition did not become coherent, and model count increased from 2 to 3. Secondary runtime was feature extraction 14.77 s, matching 66.78 s, mapper 59.31 s. No second run was required because there was no meaningful structural improvement.

## Outcome

**C**: local verified bridge geometry exists but does not materially improve global sparse reconstruction. Pairwise verified geometry alone was insufficient to create a usable incremental-SfM bridge. The 99/121 versus 102/120 result is not treated as precise numeric causal degradation; the structural observations are the extra model, non-registration of the candidate, and lack of partition merger.

## Validation

The original video, canonical selection, controlled baseline, sparse-v1, global-v1, sequential-v1, bridge-frame30-v1, raw data, and prepared data were not written. Candidate and ablation outputs are ignored. No backside data, frame 28, frame 30, alternate matcher/camera/SIFT/mapper setting, global mapper, or dense reconstruction was used.
