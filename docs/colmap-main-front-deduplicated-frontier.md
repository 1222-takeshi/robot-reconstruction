# main-front deduplicated frontier controlled reference（M3-02X）

Issue #61 は、#59 が発見したcontent duplicateを長期的なfrontier referenceから除外するためのcontrolled experimentである。canonical selection、source video、SIFT、exhaustive matcher、incremental mapper、camera model、shared intrinsics、COLMAP 4.0.1、seed `20260921`は変更していない。raw videoの再抽出、candidate追加、global/sequential mapper、dense reconstructionは行っていない。

## input deduplication

#59 / #57で使われた supplementary `frame_000003_t000019_700000.jpg`（19.7 s）は、canonical `frame_000036_t000019_500000.jpg`（19.5 s）とSHA-256 `436314ae451ac010dfc65a11a96f98af66dd7f41feb108ffe57f5b3db8343344`が完全一致する。19.7 sは独立viewpointではないため除外した。

新しい [`configs/main-front-frontier-chain-v3.json`](../configs/main-front-frontier-chain-v3.json) は、canonical 120と、content-uniqueなsupplementary 19.9 s / 21.9 s / 23.9 sだけを追跡する。各supplementaryのsource timestamp・SHA-256、source video provenance、19.7 s exclusionを記録する。

runnerはstagingされたcanonical 120のSHA-256集合、全supplementaryのSHA-256、supplementary manifestに記録したexpected hashを検証する。canonical内部、canonical対supplementary、supplementary間のいずれかにduplicateがあればfail closedする。両clean runで`input_content_hashes`は123エントリかつ123 unique hashesであった。

## controlled runs

入力は123画像、seed `20260921`、GPU SIFT exhaustive matching、incremental mapper、`SIMPLE_RADIAL`、shared intrinsicsである。新しいreferenceを確立するため、結果の良否にかかわらずclean runを2回実行した。

| metric | run 1 | run 2 |
| --- | ---: | ---: |
| input / unique content hashes | 123 / 123 | 123 / 123 |
| model registrations | 115 (34 / 81) | 115 (34 / 81) |
| unique registered images | 114/123 | 114/123 |
| canonical unique registered | 111/120 | 111/120 |
| supplementary registered | 3/3 | 3/3 |
| model count / largest | 2 / 81 | 2 / 81 |
| common registered images between models | 1 | 1 |

Exact membership is identical between the two runs. Early 34-image model = #41 early 29 (`frame001`--`027`, `029`, `036`) + canonical frame35 + supplementary 19.9 s + canonical frame37--39. Later 81-image model = #41 later 73 (`frame045`--`117`) + canonical frame41--44 + supplementary 21.9 s / 23.9 s + canonical frame39--40. The only overlap is `frame_000039_t000021_000000.jpg`, hence `34 + 81 - 1 = 114` unique registered images.

Frontier status is identical in both runs: frame37 and frame38 are early-only; frame39 is in both models; frame40 is later-only. Early/later models remain separate and are not merged. The unregistered canonical images are frame31--34 and frame118--122 (9 images).

| model | run 1: points / observations / track / reprojection | run 2: points / observations / track / reprojection |
| --- | --- | --- |
| early 34 | 4,945 / 17,956 / 3.631143 / 1.074828 px | 4,945 / 17,956 / 3.631143 / 1.074828 px |
| later 81 | 10,539 / 36,102 / 3.425562 / 1.117359 px | 11,515 / 40,035 / 3.476769 / 1.149954 px |

All cameras are `SIMPLE_RADIAL`, 2160×3840, principal point `(1080, 1920)`. Focal / radial k are early `3351.788700 / 0.054587932` in both runs; later run 1 `3350.937642 / -0.006938967`, run 2 `3327.205276 / -0.005986246`. These numerical secondary metrics vary and are not used as causal evidence. Runtime run 1 was feature 2.06 s, matching 63.46 s, mapper 90.83 s; run 2 was 1.74 s, 67.18 s, 71.71 s.

## comparison with #59

| structural metric | #59 historical input | deduplicated reference |
| --- | ---: | ---: |
| filenames | 124 | 123 |
| duplicate 19.7 s | included | removed |
| unique registered | 115 | 114 |
| model registrations | 116 (35 / 81) | 115 (34 / 81) |
| canonical registered | 111 | 111 |
| supplementary registered | 4/4 | 3/3 |
| frontier frame37--40 | all registered | all registered |
| overlap | frame39 only | frame39 only |
| early/later merge | no | no |

The only structural removal is the duplicate image itself from the early model. The frontier improvement—canonical frame37--40 registration, 111 canonical registered images, 2 models, and the frame39 overlap—survives without it.

## outcome and reference policy

**Outcome A**: Removing the exact duplicate leaves the structural result essentially unchanged. The three unique supplementary views 19.9 s / 21.9 s / 23.9 s are sufficient to reproduce the observed frontier improvement under the tested environment.

This v3 configuration is promoted as the **deduplicated frontier controlled reference** for any future main-front frontier comparison: canonical 120 + the three v3 supplementary images, explicit seed `20260921`, exhaustive matching, incremental mapper, `SIMPLE_RADIAL`, shared intrinsics, and the same COLMAP 4.0.1 environment. #41 remains the canonical 120-image reference, and #59 remains the historical 124-filename experiment containing one exact duplicate; neither historical result is rewritten.

## validation

raw video, prepared data, canonical selection, #41, #53, #55, #57, and #59 results were not changed. New databases, stages, sparse models, and logs are confined to ignored `results/colmap/main-front/deduplicated-frontier-v1/`. The baseline database copy/reset validation retained camera/images/keypoints/descriptors and cleared only `matches` / `two_view_geometries`. No backside data, frame28, or frame30 was added.
