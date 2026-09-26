# #83 M3: frame79 absolute-pose registration support 診断

## Project position

#45 M3 の read-only sparse-geometry diagnostic。#73 の deterministic R116 は #75 で dense-ineligible、#77/#79 で final pose と verified pairwise image evidence の不一致、#81 で frame78→79 の大きな差が `post_register` 時点に既存と判明した。本 Issue は reconstruction の修正・dense を行わない。

## Inputs / instrumentation provenance

主対象は #73 `results/colmap/main-front/thread-determinism-v1/single/replay-001/sparse/0`。frozen Capture B DB+WAL の isolated copy、v4 125画像、forced pair #59/#54、seed 20260921、`Mapper.multiple_models=0`、`Mapper.num_threads=1`、#73 と同じ camera/mapper options を使用。image ID #77 は isolated DB 上で `frame_000079_t000041_000000.jpg` と確認した。

COLMAP upstream は `17cb850372452b8a662ab26173c390ee612a970d`、tree `a27012c8ebb3d122ac30780501118b5445bbfd9c`。clean upstream に [#81 patch](../tools/colmap-patches/4.0.1-stage-trace.patch) を適用後、当初の frame79 patch を適用した。この**初回 primary replay 用（修正前）** patch SHA-256 は `26ee6037660cd8e945ca61d94758ce8dae3ccb0927f929c3ea5788d74090cbb1`、binary SHA-256 は `5fa6c20a72aa96ba440f5cf5bffe05c58dcc3f2dde5f875cf432a1adfc97e5ba`。source status は `incremental_pipeline.cc` と `incremental_mapper.cc` の2ファイルのみ modified。frame79 trace は memory buffer から mapper 終了時に1回書き出し、estimator・options・順序は変更していない。

exact source `src/colmap/sfm/incremental_mapper.cc:183–429` は visible Point3D gate → exact `tri_corrs` 構築・dedup → correspondence gate → `EstimateAbsolutePose` → min-inlier gate → `RefineAbsolutePose` → `SetCamFromWorld` → `RegisterFrameEvent` → inlier track continuation の順。観測点は pose estimation 直後、refinement 直後である。#81 stage 境界は `src/colmap/controllers/incremental_pipeline.cc` の registration/triangulation/local/global/final。C++ GNU 13.4.0、CUDA 12.6.85 arch 89、Release、GUI/CUDA ON、tests OFF、stock と同じ conda compiler/link flags。stock binary SHA-256 `28ae03c391f83a1043c830f05cbff7c9421f43d90621be502b5e389cca1975dd`、#81 binary `f1b8e49316fad76f25d7a0789def8d1ac674484366aee1513f9579b063c6c0e8`、本 Issue の別 binary `5fa6c20a72aa96ba440f5cf5bffe05c58dcc3f2dde5f875cf432a1adfc97e5ba`。

## Initial experimental replays

Initial primary experiment は2 replay（`results/colmap/main-front/frame79-absolute-pose-trace-v1/trace-run-001` と `trace-run-002`）で完了し、その artifacts は変更せず歴史的証跡として保持する。両 initial raw attempt JSONL の SHA-256 は `8430fceb583848b7e67dcf67c86002215c940bcdea84ccfc35a7d4fed3f86d3b`。

## Initial non-perturbation / reproducibility gates

precommitted 2 replay のみ。両回とも #73 sparse 5-file hashes が完全一致: `cameras.bin` `4febc1fa684e7052f9adf5c4df5bf1cfb9f545c0f456dad8e56a21b8972900b0`、`images.bin` `9b8312d87074175df084ae4429e572d19e9ba524befea99149dea061935079fe`、`points3D.bin` `aa4867348cce73e34423cf648e5b8a3444341cab80778f45d87247da9cf53c54`、`frames.bin` `82f3398ffa50f649d570819cd172c6d987ab77662ac965a457ec4fc68db78314`、`rigs.bin` `73e4d5f0da0a84a5711b46ae716a149f1532832f95bb09b4b01e73cf2c5afbe9`。#81 stage JSONL も既知 SHA-256 `59d4c25fe7c350270cc87eb4073a481ab2eec2717393e42c3c73f0e817f1dc61` に一致。2 replay の attempt JSONL は共に `8430fceb583848b7e67dcf67c86002215c940bcdea84ccfc35a7d4fed3f86d3b`。試行数、理由、対応 ID、mask、pose は完全一致した。

## frame79 attempt chronology / failed vs successful support

| 試行 | 既登録 | visible Point3D | `NumObservations` | exact 2D–3D候補 | RANSAC inlier | exit |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 76 | 42 | 538 | 42 | 17 | min inlier 不足 |
| 2 | 106 | 182 | 538 | 207 | 131 | success |

初回 raw trace の `num_observations=4578` は実際には `Image::NumPoints2D`（全 keypoints）であり、field 名と値の対応が誤っていた（IMPORTANT provenance defect）。一方、この節の初回 numerical diagnosis は既存 mapper log の `Image sees N / 538 points` を exact runtime `ObservationManager::NumObservations` と照合した `538` を使って算出した。したがって defect は raw trace metadata に限られ、Outcome D や科学的数値はこれに依存して変わらない。初回 artifacts を書き換えたり、当初の primary run 数を増やしたりしていない。

登録画像は30枚増加。候補 Point3D ID は初回42のうち9のみ成功時にも存在し、33は候補から外れ、198が新規に候補となった。この観測は「どの単一 mapper event が変更したか」をまだ特定しない。

## Exact 2D–3D correspondence set / RANSAC inlier support

各 `tri_corrs` の順序、point2D index/pixel、Point3D ID/xyz、track 長、支持 image IDs を estimation 前に保存。成功試行の207候補は207 unique Point3D、131 inlier（63.3%）。4×4 image grid の13/16 cell、inlier track 長 p50=5、p90=7、max=11。inlier 3D 点の PCA eigenvalue 比は 1:0.416:0.081（SfM 座標での記述値で planar 判定閾値ではない）。初回17 inlier は6/16 cell、track p50=3、PCA 比 1:0.000254:約1.5e-15 と強く集中する。

## Support-region provenance

pre=frame68–74、collapse=75–78、post-nearby=80–81、other=残り。Point3D が複数領域に接続し得るため重複計数。初回42候補のうち collapse support 38、pre 20、pre+collapse 16。17 inlier 中 collapse 16、pre 2、pre+collapse 1。成功207候補では collapse 16、pre 3、post-nearby 157、other 184。成功131 inlier では **collapse 0**、pre 1、post-nearby 109、other 123、pre/collapse/post を結ぶ inlier track は0。`other` の主成分は frame82–85、frame94–95 などの後続側であり、広範な時間帯の均等な anchor と誤読しない。上位 support は frame81 91、frame80 87、frame82 79、frame83 70、frame84 67、frame94 65 inlier tracks。

## RANSAC pose / refined pose

成功時 RANSAC camera center `[-1.48047,-1.46483,-1.64149]`、refined `[-1.47019,-1.47499,-1.63965]`（SfM 任意スケール）。RANSAC inlier residual は runtime SIMPLE_RADIAL intrinsics による直接投影で median 5.54、p90 9.89、p95 10.84 px。refined は median 5.63、p90 10.01、p95 10.87 px。131 inlier の点はいずれもカメラ前方。refined qvec/tvec/center と #81 `post_register` は `1e-12` tolerance で一致。RefineAbsolutePose が大きい 78→79 角差を新規導入した証拠はない。初回の RANSAC は17 inlier を得たが登録最小数に達せず refinement されていない。初回 RANSAC camera center は frame78 と `3.77e-9` SfM units のほぼ同一点にあるが、失敗 pose が物理的に正しいことを意味しない。

## 78→79 pairwise comparison / 79→80 control

固定参照は #79 訂正済み `intrinsics_conditioned_8point_E_from_verified_matches`。verified matches と final R116 intrinsics を固定した #77/#81 と同じ比較であり ground truth ではない。初回失敗試行の直前 #81 stage event276（既登録 ID 集合が完全一致）で、frame78 に対する初回 RANSAC 回転は5.88°、固定 E-fit との差は **1.12°**。両 center はほぼ同一点なので translation-dependent Sampson は数値的に未定義として報告しない。後の成功試行では78→79 の回転差は RANSAC pose で **71.13°**、refined/post_register で **71.30°**。固定最終 intrinsics 座標での Sampson median は 51.80→47.92 px。対照の79→80は回転差0.20→0.24°、Sampson median 1.11→1.14 px。後者が成功登録時に既登録だったことは stage trace で確認した。stage 間 intrinsics は同じではないため Sampson 値は #77 固定 intrinsics 条件での近似比較で、当時の calibrated residual と呼ばない。

## First problematic boundary / Outcome

**Outcome D — registration becomes bad only after support evolves.** 初回は collapse 側の疎でほぼ低ランクな support に偏り、17 inlier で失敗したが、その仮 RANSAC rotation は固定 pairwise E-fit と1.12°差だった。後段では候補 ID の大半が入れ替わり、成功 inlier は collapse 側を含まず frame80以降に偏る。この成功時 RANSAC rotation は E-fit と71.13°差で、refinement はほぼ維持した。一方、79→80 は小さい差であり、成功時 RANSAC が明らかな estimator bug と判断できる証拠はない。最も直接に測れた境界は **2試行間の 3D map support の変化**である。どの mapper/refinement event がその support 変化を生んだか、frame78 または79の物理 pose の真値は未確定。R116 は引き続き dense-ineligible。

## Trace metadata defect / remediation

Post-experiment IMPORTANT 修正では C++ trace を `num_observations = ObservationManager::NumObservations(image_id)`、別 field `num_points2d = image.NumPoints2D()` とした。アルゴリズム、mapper options、対応点、推定結果は変更していない。修正版 patch SHA-256 は `c682f5c764354d0477cfa984d0d187676ae16d073581e705738195d08f515ed4`、別 remediation binary SHA-256 は `03f5e459de823c3d07d45eeb64797969480c53447c08c3f0a638bcd57b0ab070`。

## Remediation replays

Remediation は修正後 instrumentation validation と非摂動性/再現性確認として、事前に固定した **ちょうど2 run** を別の `results/colmap/main-front/frame79-absolute-pose-support-v1/remediation/run-001`、`run-002` に実行した。初回 artifacts は上書きしていない。両 run はそれぞれ #73 の sparse 5-file hash gate、#81 の stage trace hash `59d4c25fe7c350270cc87eb4073a481ab2eec2717393e42c3c73f0e817f1dc61`、137 registration attempts / 114 successful registrations の sequence gate を通過した。修正版 frame79 attempt JSONL は両方 SHA-256 `2e6056ae05092ac023cc89c2dfbdd3db24ffe123e04d89c9163a82153572262a` で byte-identical。

実行時 trace と mapper log は frame79 の両 attempt について `num_observations=538` を示し、同じ image の全 `num_points2d=4578` と区別した。修正版の exact correspondence identities、RANSAC mask、pose、failure/success outcomes は initial trace の他の全項目と一致。derived analysis の `primary-equivalence.json` は `substantive_analysis_identical: true` を記録し、唯一の機械可読差分を旧 raw field 4578 から正しい 538 への修正および `num_points2d=4578` の追加として記録した。

## Numerical / scientific invariance

Outcome D は維持される。初回失敗 attempt は42候補/17 inlier、78→79 pairwise rotation disagreement 約1.12°で失敗。後の成功 attempt は207候補/131 inlier、collapse-region-connected inliers 0、78→79 disagreement 約71.13°。成功時 RANSAC pose がすでに大きく不一致で、RefineAbsolutePose はその不一致を導入していない。failed→successful attempt 間の map support 変化が最初に測定された境界であり、exact lower-level cause は未証明。point count field の訂正はこれら数値・解釈を変えなかった。

## Recommended next experiment

**1件のみ、未実施:** frame79 の2試行の間で 2D–3D 候補・inlier support の構成を変えた exact mapper/refinement event を、既存入力を固定した観測 trace で絞り込む。73→74 global BA や dense はこの Issue で扱わない。

## Artifact safety / validation

raw Capture A/B の SQLite path は開かず、DB+WAL の filesystem copy を各 remediation replay と offline analysis に用いた。raw path/symlink fail-closed は #75 既存 helper を再利用。前後の Capture B SHA-256 は DB `89cdc9b9e60f98b085355b2b0b8d1af99a78aabb1a4232c436ccd79c4b95266d`、WAL `ed265b89cd85271b0ff4b4454d5ffd3898c850480027ea6b95dd05c2b8100e20`、現 incident SHM `1ebba14273b922588cf32301a0288638c89f0ae0cbfaaaf3341cd16d4884fefd` で実行前後不変。historical SHM byte identity は #75 以来 unavailable であり、3-file exact historical identity は主張しない。代表 #73 sparse も実行前後不変。初回 generated JSONL/DB/sparse/log/analysis は ignored `results/colmap/main-front/frame79-absolute-pose-trace-v1/`、remediation outputs は ignored `results/colmap/main-front/frame79-absolute-pose-support-v1/remediation/` に保存。raw evidence は触れていない。

## 目的

#81 は frame78→79 が `post_register` 時点で既に不整合であることを示したが、その checkpoint は absolute-pose estimation、refinement、track continuation を含み、かつ evolving 3D map に依存する。本 Issue は exact runtime 2D–3D support と推定・精密化の境界を分け、異常な pose が入力 map support、EstimateAbsolutePose、RefineAbsolutePose、試行間の support 変化のどこで観測されるかを、再構成変更の前に確定するためのもの。
