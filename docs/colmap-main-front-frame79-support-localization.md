# M3: frame79 2D–3D support transition localization

## 目的

#83 は frame79 の最初の失敗試行から成功試行への 2D–3D support 変化を確認したが、
その変化を生んだ mapper event は未特定だった。本 Issue は #81/#83 の既存 trace と
attempt artifact だけを使い、成功時点で各 candidate track を支持する image の登録順序を
記述する。これにより時間的な調査文脈を示すが、candidate の生成・可視化・到達可能時点は
局所化しない。再構成、matching、feature extraction、dense は実施しない。

## Provenance / safety

入力は次の ignored artifact のみである。

- `frame79-absolute-pose-support-v1/remediation/run-001/frame79-attempts.jsonl`
- `frame79-absolute-pose-support-v1/remediation/run-001/stage-trace.jsonl`

raw Capture A/B の SQLite path は開いていない。既存の #75–#83 の raw-path fail-closed
契約、isolated DB+WAL のみを使う契約、#73 sparse hash gate は変更していない。新しい
mapper replay、instrumented build、入力変更は行っていない。

解析コードは `scripts/analyze_colmap_frame79_support_transition.py`、behavior test は
`tests/test_analyze_colmap_frame79_support_transition.py` である。

## Existing evidence

| attempt | registered | candidates | RANSAC inliers | result |
| --- | ---: | ---: | ---: | --- |
| failed | 76 | 42 | 17 | `insufficient_ransac_inliers` |
| successful | 106 | 207 | 131 | `success` |

成功候補は失敗候補と比較して、new 198、lost 33、shared 9 Point3D IDs である。
各 successful candidate について、successful attempt 時点の track support image のうち
最後に登録された image の `post_local_refinement` checkpoint を集計した。これは成功時点で
観測された最新 support observation の登録イベント分布であり、Point3D／candidate の生成時刻、
frame79 からの到達可能時刻、またはその event における初出を意味しない。

## 最新support observationの登録イベント分布と時間的文脈

new 198 candidate IDs の latest-support-observation distribution は次の通りである。

| checkpoint | image | source filename | new candidates |
| ---: | ---: | --- | ---: |
| 374 (`post_local_refinement`) | 79 | `frame_000080_t000041_500000.jpg` | 112 |
| 371 (`post_local_refinement`) | 78 | `frame_000081_t000042_000000.jpg` | 45 |
| 322 ほか | 複数 | frame84 以降など | 41 |

したがって 157/198 (79.3%) では、successful時点のtrack中で最後に登録されたsupport imageが、
frame79 (image ID 77) の成功試行直前に登録された次の2画像だった。これはlatest-support observation
の時間的な関連を表し、Point3D生成・frame79 candidate到達可能性との直接因果や初出を示さない。

- image ID 78: events 369–371 (`post_register` → `post_triangulate` → `post_local_refinement`)
- image ID 79: events 372–374 (`post_register` → `post_triangulate` → `post_local_refinement`)
- target frame79 (image ID 77): event 375 の `post_register`

これらはtarget frame79 registration前に記録された直近2つの registration triplet を示すだけで、
既存 evidence が候補supportの出現をこの区間に局所化したわけではない。失敗試行は event 276
(`post_local_refinement`, image ID 109) 後、成功試行は event 374 後に発生している。

## Interpretation

既存 artifact からは、frame79 の candidate set が失敗時と成功時で変化したこと、および
successful時点のnew candidateの多くで、最後のsupport observationが直前のimage ID 78/79に
属することが確認できる。一方、stage trace は各 checkpoint で Point3D ID と frame79 candidate
reachability を保存していないため、support変化の最初のevent、Point3Dの作成時点、または
availabilityの原因は特定できない。次のどれかは判別できない。

- triangulation が新しい Point3D を生成した
- local refinement が既存 Point3D を frame79 から可視化可能にした
- 既存 Point3D の track continuation が support を増やした
- それ以前の event で作られた点が、後続登録後に初めて candidate になった

従って本 A1 の結果は **support増加を伴う時期の近傍を記述できたが、support出現eventは未局所化**
であり、単一stageの断定は未解決である。これだけでは #79 の controlled intervention を
一つに絞る根拠はない。collapsed frame75–78 geometry が直接 new successful inlier を支えたとは
解釈しない。

## Outcome

既存 evidence に基づく A1 の判定は **時間的な関連は記述できたが、support出現のevent境界は
未解決**である。
#83 の Outcome D（support state evolves between failed and successful attempts）と、R116 の
dense eligibility = No は変更しない。

## Recommended next experiment

1件のみ未実施で推奨する。image ID 78/79 の各 `post_register`、`post_triangulate`、
`post_local_refinement` 後に frame79 の exact candidate Point3D IDs を read-only snapshot
する最小 observational trace を、#73 hash gate と既存 sequence gate 付きで実施する。
この Issue では実行しない。
