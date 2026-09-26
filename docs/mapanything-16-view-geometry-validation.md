# M7: MapAnything 16-view 候補の内部ジオメトリ検証

## プロジェクト上の位置

- Issue: #104、親 #49。診断は完了。候補を合格・Fusion eligible と認定するものではない。
- Candidate: `mapanything-main-front-v4-subset16-apache-seed42`（M5 #99 / PR #103）。
- Outcome B — 内部形状には利用可能な兆候があるが、対象範囲は materially incomplete。
- Candidate state: `metric-validation-pending / coverage-incomplete`。
- Dense eligibility / Fusion eligibility: No。MapAnything 候補の再推論、32-view 実験、物理測定は行っていない。

## 候補の来歴・artifact integrity

入力は v4 の時刻順125枚から事前選定された16枚（2.0–62.5秒）。MapAnything 1.1.4、source commit `3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9`。全16入力のファイル名・SHA-256がinput manifestと一致し、別画像への置換はなかった。既存のGLB、COLMAP出力、レポートは変更していない。

| Artifact | SHA-256 |
|---|---|
| input manifest | `e84c2078d49de60bd9f3385d921d712146d595188b2d30884ec7f731daf15157` |
| M7 manifest | `7ab1d83130b33ebfdba08eca58006b5e29a4115c84d742d562708185cba5a019` |
| #99 M7 report | `983694180bd54abce052289593be99fad6ced641bd2c998ff496c7e672b8499c` |
| GLB (84,764,792 bytes) | `28cfffa43ee59c5f90190992ee82ca6cb7e5110757fe8b789e88533ecc2b38c1` |
| `cameras.bin` | `36936b3893573db613a231c5ca9e9035bf844e6988f006a259571c68a30203cd` |
| `images.bin` | `a0b2664f755f731b53f6e0f34b7dbb548fe30d045ac3642648f8625c9bd7402c` |
| `points3D.bin` | `6d56ab5492b422fe7bc2a0d47419f79fcfa8870c09b26e1b784a17c9f7f0fca6` |
| `points.ply` | `17fc44b9a8a66f3bc6371f399df3c0bcdda85c4322ac89b3c62b93a6e19349f8` |

再解析した全主要artifact hashは、#99 provenanceと一致した。

## Sparse / COLMAP構造

- 16/16 expected images registered、16個の独立 `PINHOLE` cameras（294×518）、243,864 Point3D、1,621,019観測。期待外・未登録画像なし。
- camera pose / parameter、quaternion、Point3D座標、track参照はすべてfinite。ID重複・範囲外参照・track参照不整合なし。
- track長: min 0、median 5、mean 6.647、p90 15、p95 16、max 16。長さ0: 764点（0.31%）、長さ1: 34,111（13.99%）、長さ2: 39,269（16.10%）、長さ3以上: 169,720（69.59%）。2-view track上の観測は78,538。
- 1画像ごとのPoint2D数 / Point3D観測数（このexportでは両者が一致）:

| 秒 | ID | 数 | 秒 | ID | 数 |
|---:|---:|---:|---:|---:|---:|
| 2 | 1 | 114,082 | 33.5 | 9 | 94,102 |
| 6 | 2 | 134,642 | 37.5 | 10 | 89,306 |
| 10 | 3 | 102,950 | 41.5 | 11 | 104,367 |
| 14 | 4 | 115,425 | 45.5 | 12 | 97,592 |
| 19.5 | 6 | 111,614 | 50 | 13 | 106,777 |
| 21.9 | 5 | 103,053 | 54 | 14 | 92,802 |
| 25 | 7 | 88,916 | 58 | 15 | 78,459 |
| 29 | 8 | 88,421 | 62.5 | 16 | 98,511 |

  Image ID 5は21.9秒に割り当てられ、19.5秒のID 6より時刻順で後に現れるため、model ID順ではなくtimestampで集計した。
- Exported COLMAP representation内の再投影残差は1,621,019件で mean `2.96e-5 px`、median `2.06e-5`、p90 `6.11e-5`、p95 `8.68e-5`、p99 `1.67e-4`、max `0.00159 px`。これは出力pixel grid上でのexport-specificな内部整合性であり、MapAnything生成の対応関係に依存する。通常の独立SfM残差・校正精度・物理正確さとは直接比較できず、独立合格根拠にしない。
- Point3D robust 1–99% bbox extentは`[8.48, 6.99, 9.53]`、diagonal 14.55任意単位。full bboxは`[9.41, 8.42, 11.80]`、diagonal 17.28。PCA axis standard-deviation ratio `[1, 0.850, 0.538]`。16³ voxel分割で上位1% voxelに点の8.16%が入り、全点が単一極端外れ値に集約されている状態ではない。これは背景混入やobject segmentationの除外を意味しない。

## カメラ軌跡 / 独立pairwise evidence

実際のtimestampで並べた隣接15ステップのcamera-center移動は1.319–3.951任意単位（robust trajectory extentの16.5–49.3%）、重複center検出なし。center-stepのMAD外れ値はなし。相対回転はmedian 38.40°、range 12.79–105.90°。58→62.5秒の最終stepは105.90°で角速度のrobust上側外れ値となった。以下は各stepの値。center extentは全camera center間距離の95 percentile（8.019任意単位）で正規化。

| 時刻 (s) | Δt (s) | center距離 | 正規化距離 | 相対回転 | raw / verified matches |
|---|---:|---:|---:|---:|---:|
| 2→6 | 4.0 | 2.969 | 0.370 | 31.92° | 24 / 0 |
| 6→10 | 4.0 | 3.951 | 0.493 | 39.36° | 20 / 0 |
| 10→14 | 4.0 | 3.392 | 0.423 | 47.38° | 19 / 0 |
| 14→19.5 | 5.5 | 1.639 | 0.204 | 28.68° | 62 / 37 |
| 19.5→21.9 | 2.4 | 2.200 | 0.274 | 29.66° | 20 / 0 |
| 21.9→25 | 3.1 | 1.617 | 0.202 | 27.93° | 31 / 0 |
| 25→29 | 4.0 | 1.641 | 0.205 | 12.79° | 36 / 0 |
| 29→33.5 | 4.5 | 2.905 | 0.362 | 47.18° | 36 / 0 |
| 33.5→37.5 | 4.0 | 2.878 | 0.359 | 38.40° | 39 / 0 |
| 37.5→41.5 | 4.0 | 2.348 | 0.293 | 39.01° | 69 / 0 |
| 41.5→45.5 | 4.0 | 1.319 | 0.165 | 16.05° | 73 / 15 |
| 45.5→50 | 4.5 | 3.495 | 0.436 | 41.98° | 58 / 0 |
| 50→54 | 4.0 | 2.827 | 0.352 | 33.72° | 100 / 35 |
| 54→58 | 4.0 | 3.466 | 0.432 | 62.44° | 26 / 0 |
| 58→62.5 | 4.5 | 3.894 | 0.486 | 105.90° | 51 / 0 |

物理camera pose ground truthがないため、視点変更を物理的不可能とは判定しないが、最後のstepは要確認の局所pose警告として残す。

既存Capture Bから取り出した隣接pairのverified 2D–2D対応を、MapAnything 1.1.4 pinned preprocessing（aspect-preserving resize後の中央整数crop）に写像し、crop外点を除外して評価した。pairwise provenanceは `intrinsics_conditioned_8point_E_from_verified_matches`。MapAnything候補intrinsicsで条件付けた診断であり、ground truthではない。

| Candidate時刻 pair | raw matches | verified inliers | pairwise / candidate relative rotation | disagreement | pairwise Sampson median / p95 (px) |
|---|---:|---:|---:|---:|---:|
| 14→19.5 s | 62 | 37 | 14.56° / 28.68° | 38.51° | 3.34 / 7.33 |
| 41.5→45.5 s | 73 | 15 | 24.39° / 16.05° | 21.66° | 12.30 / 41.48 |
| 50→54 s | 100 | 35 | 7.78° / 33.72° | 37.49° | 4.32 / 25.71 |

残る12/15 pairはstored `TwoViewGeometry` config 0でverified inliersなし。よって独立pairwise比較は限定的だが、利用可能な3 pair中の大きな回転差は内部pose整合性の警告である。一方、これだけでOutcome C（重大な幾何破綻）や物理pose異常を断定しない。対応数とpairwise residualのばらつきが限定的評価を制約する。

## Mesh構造 / 背景 / 外れ値

- GLBは16 scene nodes、2,161,096 finite vertices、4,181,078 finite faces。face indexはすべて対応するvertex array範囲内。
- node内のtriangle-connectivity成分は合計1,236、boundary edges 140,110、non-manifold edges 0、watertight nodes 0。最大成分は239,704 faces（全faceの5.73%）。ただし16 source nodes間でvertex weldingしていないため、これらをrobot-part分割・object fragmentationの直接指標として扱わない。
- duplicate vertex 2、unreferenced vertex 0、zero-area face 4、near-zero-area face 4。最大triangle aspect ratioは極端な細長い面の存在を示す。メッシュを修正・除去・cleaningしていない。非watertightはCAD用途の即時失格とはしない。
- robust 1–99% bbox extent `[7.21, 5.76, 7.46]`、diagonal 11.87任意単位。full bbox extent `[9.42, 8.42, 11.60]`、diagonal 17.15。PCA axis standard-deviation ratio `[1, 0.906, 0.548]`。単位・scaleは不明。
- 診断renderでは中央に車輪・シャーシ・上部基板に見えるまとまった形がある一方、周囲に広い規則的な平面状・散在geometryも見える。作業台／背景の混入可能性は示すが、背景が支配的とは断定しない。M6 maskingは開始しない。

## 目視確認 / coverage

ignored diagnostic artifacts:

- `results/mapanything/main-front/gpu-run-v1/geometry-validation-v1/renders/mesh-geometry-views.png`
- `results/mapanything/main-front/gpu-run-v1/geometry-validation-v1/renders/mesh-vertex-color-views.png`
- `results/mapanything/main-front/gpu-run-v1/geometry-validation-v1/renders/source-16-view-contact-sheet.jpg`

6方向＋isometricの形状のみ / vertex-color renderと、16画像contact sheetを生成し、実際に目視した。車輪・シャーシ・上部基板から成るrobot-likeな形は視認でき、明白な重複mesh形状は静止画から確認できなかった。背景面と散在fragmentは視認できるが、renderは診断用であり、metricやtopologyの合格試験ではない。camera-center collapseの評価は別途trajectory数値による。

Contact sheetはmain-front subsetの前面・側面・上面寄りviewを示し、separate backside sourceは一切含まない。robot全周、後面、下部等を十分coverしたとは言えない。このため全体形状を用いたphysical dimension validationへ進む前にbackside coverageを補う必要がある。

## Outcome / 候補状態

**Outcome B — 内部的に利用可能な兆候はあるが、coverageが大きく不完全。** モデルintegrityにはblocking violationがなく、trajectory collapse/重複centerも観測しなかった。車輪・シャーシ・上部基板に見える中央形状も可視だが、限定的pairwise pose警告、最終回転step外れ値、背景可能性は未解決であり、internal geometryを全面的に合格認定しない。主な明確な判定は、16-view main-front subsetだけではseparate backsideの被覆を立証できないこと。

Candidate status: `metric-validation-pending / coverage-incomplete`。`internal-geometry-validated`、metric/CAD validated、dense eligible、Fusion eligibleにはしない。物理測定の依頼は現時点では不要。

**次の実験は1件のみ:** `M5: reconstruct backside MapAnything candidate for later registration`。既存RTX 4070 SUPER profileに基づきview数を事前固定し、後でregistration/integration可能な別候補として作る。このIssueでは実施しない。

## Artifact safety / 制限事項

Raw Capture Bはfilesystem hashのみ取得し、SQLiteで開いていない。DB+WALをisolated working copyへコピーし、そのcopyだけでpairwise queriesを行った（SHMはcopyせず、作業copy内でのみ生成許可）。raw Capture B DB/WAL/現SHMのbefore/after hashは同一: DB `89cdc9b9e60f98b085355b2b0b8d1af99a78aabb1a4232c436ccd79c4b95266d`、WAL `ed265b89cd85271b0ff4b4454d5ffd3898c850480027ea6b95dd05c2b8100e20`、SHM `1ebba14273b922588cf32301a0288638c89f0ae0cbfaaaf3341cd16d4884fefd`。working copy DB/WALのhashもDB/WALと一致。既知incidentによりhistorical SHM byte identityは失われているため、historical three-file byte identityは主張しない。これはsemantic corruptionの証明ではない。

Raw evidenceやcandidate artifactの内容は変更されていない。SQLite path validationはraw Capture A/B内のpathおよびsymlinkを拒否する。SHM hashが過去incident時点の状態と異なることは、semantic DB corruptionの証明ではない。物理scale/寸法、camera ground truth、CAD dimensional accuracy、mesh final qualityは未評価。MapAnything 16/125 view subsetの結果をfull captureへ一般化しない。

## Validation / review

- `PYTHONPATH=. .venv-m3-02/bin/pytest -q` — 202 passed
- `.venv-m3-02/bin/python -m compileall -q scripts tests`
- `/home/mtake/.venvs/mapanything-1.1.4-gpu/bin/ruff check scripts/validate_mapanything_candidate_geometry.py tests/test_validate_mapanything_candidate_geometry.py`
- `/home/mtake/.venvs/mapanything-1.1.4-gpu/bin/ruff format --check scripts/validate_mapanything_candidate_geometry.py tests/test_validate_mapanything_candidate_geometry.py`
- `git diff --check`
- read-only reviews: geometry/math、photogrammetry/coverage、CAD/artifact safety。修正後の再reviewでBLOCKING / IMPORTANTなし。

診断再実行command（SQLiteが読むのは `inspect-copy` から複製したignored working copyだけ）:

```bash
/home/mtake/.venvs/mapanything-1.1.4-gpu/bin/python scripts/validate_mapanything_candidate_geometry.py --verified-db-source results/colmap/main-front/pre-mapper-handoff-v1/pre-mapper/capture-B/inspect-copy --pairwise-work-dir results/mapanything/main-front/gpu-run-v1/geometry-validation-v1/pairwise-db-working-copy-corrected-coordinate-map-001
```

解析JSONとrenderは `results/mapanything/main-front/gpu-run-v1/geometry-validation-v1/` 内のignored artifact。

Issue/PR lifecycle: #104、Resultは診断が完遂した意味でSuccess（候補合格を意味しない）。Project custom fieldsがAPIで更新不能なら、Status Done / Result Successは手動更新が必要。

## 目的

MapAnything 16-view candidateは正常に生成され、M7の初回candidate reportも得られたが、生成成功だけでは内部整合性、全周被覆、実寸精度、Fusion suitabilityは証明されない。このIssueは再推論や物理scale導入をせず既存候補を検査し、限定的な幾何警告を保ったまま、明確な背面被覆不足により候補を測定・Fusion工程へ進める前に別backside候補が必要かを判断する。
