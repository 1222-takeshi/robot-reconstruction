# #77 M3: frame70–79 local pose diagnosis in deterministic R116

## Project position

#75 は #73 deterministic R116 の局所 pose collapse を確認したが、機構は未特定だった。#77 は同一 sparse、既存 DB/WAL・画像・mapper log の読み取り専用診断で、弱い撮影幾何、pairwise と final pose の不一致、track 問題、解析実装誤りを切り分ける。metric/CAD 精度、dense 品質は扱わない。

## Inputs / provenance

- Primary sparse: `results/colmap/main-front/thread-determinism-v1/single/replay-001/sparse/0`。#73 の cameras/images/points3D/frames/rigs SHA-256 はそれぞれ `4febc1fa684e7052f9adf5c4df5bf1cfb9f545c0f456dad8e56a21b8972900b0`、`9b8312d87074175df084ae4429e572d19e9ba524befea99149dea061935079fe`、`aa4867348cce73e34423cf648e5b8a3444341cab80778f45d87247da9cf53c54`、`82f3398ffa50f649d570819cd172c6d987ab77662ac965a457ec4fc68db78314`、`73e4d5f0da0a84a5711b46ae716a149f1532832f95bb09b4b01e73cf2c5afbe9`。
- #75 `results/colmap/main-front/r116-geometry-validation-v1/analysis.json`、#73 `single/replay-001/mapper.log`、prepared canonical source images、v4 timestamp manifest、既存 auto R116 8件のみを使用。新しい mapper・matching・BA・dense は実行していない。
- DB は historical hash が intact な Capture B `database.db` + `database.db-wal` の隔離コピーのみを SQLite で開いた。#67 semantic state と #75 にて一致確認済みで、今回も #75 の `semantic_recovery` を再検証した。SHM の historical byte identity は失われたまま。

## Pose-convention verification

COLMAP 4.0.1 commit `17cb850372452b8a662ab26173c390ee612a970d` の `rigid3.h`、`image.cc`、binary/text IO を確認した。画像 pose は world-to-camera `cam_from_world`、binary/TXT は `QW,QX,QY,QZ,TX,TY,TZ`。 `R=R(q)`、`x_cam=R x_world+t`、`C=-R^T t`、`R_21=R_2 R_1^T`。

repository binary parser と、同ビルドの `colmap model_converter --output_type TXT` を独立経路として frame68,70,71,75,78,79,81 の image ID、qvec/tvec、center を照合した。各 qvec norm は1、pose 最大差0、center 最大差0（照合許容差 `1e-12`）。70→71=80.53858°、78→79=72.29259°を両経路で再現した。#75 の pose convention 誤り（Outcome D）は支持されない。pycolmap は使用環境に無いため使っていない。

## Local frame70–79 summary

canonical/supplementary を #75 と同じ timestamp 正規化で結合し、frame68–81 が35.5–42.0 sで0.5 s刻みと確認した。image ID順やファイル名順では解析していない。各 frame の image ID、timestamp、world-to-camera qvec/tvec、center、Point3D observation、reprojection median/p95、最大 ray 角 median/p10 は ignored `analysis.json` の `frames` に全件収録した。

| frame | image ID | Point3D observations | residual median px | max-ray angle median ° |
| --- | ---: | ---: | ---: | ---: |
| 68 | 66 | 92 | 0.96 | 16.86 |
| 69 | 67 | 100 | 1.12 | 16.79 |
| 70 | 68 | 33 | 1.27 | 20.05 |
| 71 | 70 | 118 | 1.46 | 10.31 |
| 72 | 69 | 238 | 1.24 | 14.87 |
| 73 | 71 | 103 | 1.21 | 16.39 |
| 74 | 73 | 13 | 1.43 | 49.41 |
| 75 | 75 | 32 | 0.97 | 2.77 |
| 76 | 76 | 74 | 1.00 | 2.00 |
| 77 | 72 | 73 | 0.72 | 2.10 |
| 78 | 74 | 80 | 0.87 | 2.05 |
| 79 | 77 | 138 | 1.42 | 12.90 |
| 80 | 79 | 643 | 1.20 | 7.15 |
| 81 | 78 | 1,574 | 1.04 | 3.47 |

frame75–78 center の最大相互距離は `5.34e-9` SfM units（全 camera trajectory の robust extent `11.7777`）。この数値上の collapse と frame78→79 の大きな step は #75 と一致する。

## Two-view geometry

隔離 DB の13隣接 pairは全て COLMAP 4.0.1 `UNCALIBRATED=3` で、F と H blob は存在し、E、stored `cam2_from_cam1` qvec/tvec は NULL。DB schema に stored triangulation angle は無い。F/E/H、raw/verified 件数、config、stored pose の有無は `analysis.json` の `pairs` に記録した。COLMAP enum は `2 CALIBRATED`、`3 UNCALIBRATED`、`4 PLANAR`、`5 PANORAMIC`、`6 PLANAR_OR_PANORAMIC`、`8 MULTIPLE`、`9 CALIBRATED_RIG`。config3 の F を metric pose と誤読しない。

| pair | raw / verified | config | final rotation ° | pairwise rotation ° | disagreement ° |
| --- | ---: | --- | ---: | ---: | ---: |
| 68→69 | 381 / 263 | 3 | 5.15 | 5.52 | 0.40 |
| 69→70 | 179 / 71 | 3 | 5.80 | 3.31 | 2.58 |
| 70→71 | 94 / 21 | 3 | 80.54 | 2.43 | 80.71 |
| 71→72 | 190 / 111 | 3 | 7.94 | 7.84 | 0.24 |
| 72→73 | 529 / 400 | 3 | 8.16 | 7.58 | 0.66 |
| 73→74 | 698 / 552 | 3 | 45.26 | 7.53 | 52.41 |
| 74→75 | 631 / 500 | 3 | 8.78 | 6.99 | 12.50 |
| 75→76 | 687 / 560 | 3 | 2.78 | 5.25 | 3.71 |
| 76→77 | 1,627 / 1,463 | 3 | 1.40 | 3.94 | 3.61 |
| 77→78 | 1,728 / 1,570 | 3 | 3.48 | 4.83 | 1.98 |
| 78→79 | 271 / 165 | 3 | 72.29 | 5.12 | 72.95 |
| 79→80 | 297 / 188 | 3 | 6.68 | 6.87 | 0.33 |
| 80→81 | 726 / 549 | 3 | 7.02 | 7.05 | 0.52 |

「pairwise rotation」は stored pose ではない。既存 verified match を最終 R116 の `SIMPLE_RADIAL` intrinsics で undistort し、正規化8点法と essential singular-value constraint で E を**再推定**して4解を positive-depth 最大数で選んだ **intrinsics-conditioned pairwise pose estimate**。DB F を単純に `KᵀFK` として undistorted 座標で使っていない。intrinsics は calibrated ground truth ではなく、8点推定値も ground truth ではない。上表の正常隣接 pair で小差が多く、異常3 pair の大差が残る。translation は方向角のみ比較し、2-view scale は比較しない。70→71=123.2°、73→74=78.3°、78→79=76.2°の方向差。center collapse 内部 pair の final translation 方向は数値的に不安定なので比較しない。panoramic/ambiguous config から translation は推定しない。

Post-merge provenance correction (#79): config3 の machine-readable `pose_eligibility` を、実際の verified match 由来・intrinsics-conditioned normalized 8-point E fit を示す `intrinsics_conditioned_8point_E_from_verified_matches` に訂正した。誤りは旧 label のみで、数値診断と Outcome B は変更していない。

## Final-pose vs pairwise consistency

`SIMPLE_RADIAL` の `k=0.01046898` を逆変換した normalized image coordinates で、`sqrt(Sampson)` を focal 倍した近似 px 値を計算した。final pose の `E=[t_21]_×R_21` と、undistorted verified matches から8点法で再推定した E を**同じ correspondences**で比較した。8点法は追加 matching ではなく、既存 verified match に条件付けた解析である。raw pixel と stored F を直接用いた Sampson 値は別に記録し、70→71、73→74、78→79 の中央値はそれぞれ1.05、0.88、1.37 px。8点 E fit は raw F より適合が弱い pair もあり、とくに70→71 は21 inliersで E-fit median 39.27 px、78→79 は15.26 pxである。このため条件付き pairwise pose の数値を精密な相対姿勢 ground truth と扱わない。数値上ほぼゼロの baseline では final E の方向が不安定なため final epipolar residual は欠測とした。診断値であり単一閾値では判定しない。

| pair | final median / p90 px | undistorted E-fit median / p90 px |
| --- | ---: | ---: |
| 68→69 | 1.02 / 3.03 | 1.58 / 3.89 |
| 70→71 | 309.27 / 422.40 | 39.27 / 58.21 |
| 73→74 | 114.97 / 387.47 | 4.21 / 5.99 |
| 75→76, 76→77, 77→78 | 欠測（center collapse） | 14.75 / 16.76、1.05 / 2.56、4.66 / 6.58 |
| 78→79 | 52.40 / 196.41 | 15.26 / 26.01 |
| 80→81 | 1.11 / 3.13 | 5.74 / 9.55 |

最終 R116 の3つの大回転遷移は、DB 内の pairwise verified image measurements を説明しにくい。特に73→74は552 inliersで E-fit 4.21 px に対し final 114.97 px。70→71と78→79は E-fit 自体の残差も大きく、独立した metric pose ground truth のようには扱わない。#75 の低い Point3D reprojection は、同じ Point3D track に採用されなかった多数の verified pairwise match を覆い隠す。

## Image-space correspondence motion

verified match の中央値移動は 70→71=500.6 px、73→74=128.0 px、75→76=185.5 px、76→77=58.0 px、77→78=148.5 px、78→79=321.4 px。p90、4×4 grid occupancy、8方向 histogram と direction resultant は `analysis.json` に保存した。問題3 pair の first-image grid 占有は9/16、16/16、13/16で、少なくとも73→74は狭い画像隅だけの支持ではない。75–78 内部も15–16/16 grid へ広く対応がある。方向が集中する pair が多いが、これだけで純回転や平面性を確定しない。全13 pair が config3 であり、PANORAMIC/PLANAR_OR_PANORAMIC 判定は無かった。

## Track continuity

pre=68–74、collapse=75–78、post=79–81。局所 Point3D は2,402点で、membership 別は pre only 471、collapse only 88、post only 1,829、pre+collapse 8、collapse+post 5、pre+post 0、3領域全て1。両側へ橋渡しする track は極めて少ない。bridging track の length・領域別 observation・reprojection・最大 ray 角・最大 camera baseline は `analysis.json` に記録した。少ない bridge は pose の拘束不足に整合するが、pairwise epipolar 不一致の存在を消さない。

## Local connectivity

同一 deterministic model の Point3D ID と DB verified edge を別々に比較した。frame75–78 内部では 76↔77 が1,463 verified / 54 shared Point3D、77↔78 が1,570 / 59、76↔78 は808 / 62。一方、74↔75 は500 verified / **2 shared**、78↔79 は165 / **5 shared**。73↔74 は552 verified / **2 shared**。各 frame の登録済み近傍上位、pair ごとの shared track 数と viewing-ray 角 median/max は `analysis.json` に記録した。collapse group 内の pairwise image geometry は比較的一貫するが、前後への 3D anchoring は乏しい。これは Case 1 に近い。

## Mapper chronology

既存 #73 mapper log の `Registering image` 行と、その次の attempt までの `Could not register` 行を対応付けた。frame77（image #72）が先に成功し、frame75（#75）、76（#76）が続く。その直後に log line186 で `Retriangulation and Global bundle adjustment`、次に frame78（#74）、74（#73）、73（#71）、72（#69）が成功する。frame70 は初回失敗後 line312、frame79 は初回失敗後 line292、frame80/81 も後半で成功した。frame71 はさらに後段 line337。局所 BA の明示 log 行は無く、起きなかったとは断定しない。登録順は timestamp 順ではない。この順序は関連付けであり、BA が異常の原因だったとは主張しない。

## Auto-R116 secondary comparison

既存 auto R116 8件を全共通116 center で deterministic R116 に Sim(3) 整列した。frame75–78 center の diameter / reference robust extent は auto 8件の median 0.0476、範囲 `3.1e-10–0.2318`。8件中1件は数値的 collapse があり、他は程度が異なる。70→71 回転は auto 6.1–52.2°、78→79 は5.1–100.0°で、異常な遷移が別フレームへ移る例もある。auto 001/002 では70→71と78→79が約5–7°で、少なくとも局所的により滑らかな geometry が存在する。各 frame の aligned center/orientation 差と各 model の局所 step は `analysis.json` に収録。auto model は ground truth ではない。

## Source-image inspection

ignored `contact-sheet-frame68-81.png` を実見した。70/71、73/74、75–78、78/79 は被写体の wheel・board・wiring・grid background が連続して見え、画面内の位置・切り取りは徐々に変化する。75–78 でも画像は同一ではなく、目立つ全面遮蔽や極端な blur は見られない。green grid background が多くの画面を占める。画像の見た目から物理 camera pose を定量推定したり、最終 pose が物理的に不可能と断定したりしない。

## Outcome

**Outcome B — final R116 pose conflicts with pairwise evidence.** 独立 TXT 経路で pose convention は一致した。DB config3 の F は calibrated ground truth ではないものの、正常 pair と比べて異常3 pair では final pose 回転・epipolar residual が大きく乖離し、verified match は広い画像領域に存在する。少数の bridge track と低角度 geometry は局所解を弱く拘束した可能性があるが、現在測定できた最も直接的な説明は「最終 R116 pose が pairwise image geometry と整合しない」ことである。どの mapper/BA stage がその解を作ったかは未特定。metric/CAD 精度と物理 pose ground truth は無い。R116 は昇格せず、dense eligibility は No のまま。

## Recommended next experiment

**1件のみ:** frame70–79 の最初の局所 pose divergence 周辺で、既存入力と条件を固定した controlled mapper/BA stage diagnostic を行い、どの段階で pairwise 整合性が失われるかを測る。#77 では実行しない。

## Artifact safety

raw Capture B の DB/WAL/現状 SHM SHA-256 はそれぞれ `89cdc9b9e60f98b085355b2b0b8d1af99a78aabb1a4232c436ccd79c4b95266d`、`ed265b89cd85271b0ff4b4454d5ffd3898c850480027ea6b95dd05c2b8100e20`、`1ebba14273b922588cf32301a0288638c89f0ae0cbfaaaf3341cd16d4884fefd`。解析前後で不変。sparse 5ファイルも上記 #73 hash と一致。raw SQLite は直接開かず、#75 の realpath/symlink fail-closed と DB+WAL 隔離コピーを再利用した。生成 TXT/JSON/PNG は `results/colmap/main-front/r116-local-pose-diagnostic-v1/` 内で Git ignored。

## Validation

Pose 独立経路の差0、13 pair の DB geometry/schema、局所 timestamp、#75 anomaly の再現、raw/sparse hash 前後不変を確認した。診断画像は実見したが、物理 ground truth はない。

## Tests / static analysis

`PYTHONPATH=. .venv-m3-02/bin/pytest -q` は119件 pass（#75 終了時の102件に局所診断17件を追加）。`.venv-m3-02/bin/python -m compileall -q scripts tests`、変更 Python file の `.venv-m3-02/bin/ruff check` / `ruff format --check`、`git diff --check` も pass。synthetic test は qvec、camera center、relative rotation/translation direction、config eligibility、SIMPLE_RADIAL 逆変換、undistorted 8点 E fit、epipolar residual、cheirality、timestamp、track span/共有 track、stored pair pose 逆転、mapper attempt と成功、raw-path/symlink 保護を検証した。

## Review

COLMAP pose / TwoViewGeometry、track / epipolar / local geometry、scientific interpretation / artifact safety の3観点で独立 read-only review を完了した。DB F の歪み座標系の誤用と、8点ちょうどの場合の SVD nullspace 問題を修正し、最終再レビューで BLOCKING / IMPORTANT は残らなかった。

## PR size

変更は本報告、局所診断 script、behavior tests の3ファイル・1,519行。約500行の目安を超えるが、pose convention gate、同一13 pair の image/track/mapper/auto evidence、図表とテストは1つの Outcome 判定に依存しており、独立した別 Issue/PR に切り出せる無関係な変更はない。#75 の安全な共通 helper を再利用し、画像や DB・sparse を変更しない。

## 目的

#75 が確認した再現性のある局所 sparse anomaly について、再構成条件を変更する前に測定上の機構を切り分けるため。pairwise と final SfM pose の不一致を実測で特定し、次の一件の controlled stage diagnostic を狭く定義できるようにする。
