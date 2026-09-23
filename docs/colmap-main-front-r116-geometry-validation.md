# #75 M3: deterministic R116 sparse geometry validation

## Project position

#73 は frozen Capture B からの single-thread mapper 出力が、tested environment で 10/10 byte-identical なことを示した。再現性だけでは幾何の正しさは分からないため、#75 はその R116 が後続の別 M3 dense 実験の sparse 入力として内部整合的かを調べる。物理 scale、mm 精度、CAD 寸法精度は対象外であり、測定値を仮定しない。

## 目的

決定論的に再現できる sparse model も幾何的に正しいとは限らない。密再構成の前段としての内部整合性を確認し、metric/CAD 精度の評価とは切り分ける。

## Candidate provenance

対象は `results/colmap/main-front/thread-determinism-v1/single/replay-001/sparse/0` のみ。#73 single 10 replay の以下の各 SHA-256 は全件一致した。source は v4 の125画像、#67 Capture B の DB/WAL、強制 first pair #59=`frame_000059_t000031_000000.jpg` / #54=`frame_000057_t000030_000000.jpg`、`Mapper.multiple_models=0`、`Mapper.num_threads=1`、default/mapper seed `20260921`、共有 `SIMPLE_RADIAL`。COLMAP は CUDA build 4.0.1 commit `17cb850372452b8a662ab26173c390ee612a970d`、binary SHA-256 `28ae03c391f83a1043c830f05cbff7c9421f43d90621be502b5e389cca1975dd`。v4 manifest SHA-256 は `47857fd01f22d70deebb12456cb5332d34c6b6889cf6ffe0518c01f493242d28`。

| sparse file | SHA-256 |
| --- | --- |
| `cameras.bin` | `4febc1fa684e7052f9adf5c4df5bf1cfb9f545c0f456dad8e56a21b8972900b0` |
| `images.bin` | `9b8312d87074175df084ae4429e572d19e9ba524befea99149dea061935079fe` |
| `points3D.bin` | `aa4867348cce73e34423cf648e5b8a3444341cab80778f45d87247da9cf53c54` |
| `frames.bin` | `82f3398ffa50f649d570819cd172c6d987ab77662ac965a457ec4fc68db78314` |
| `rigs.bin` | `73e4d5f0da0a84a5711b46ae716a149f1532832f95bb09b4b01e73cf2c5afbe9` |

#73 の証明範囲は frozen handoff 以降の mapper 出力である。raw video から sparse までの全工程が bitwise deterministic と主張しない。

## Artifact incident

前回の中断時、raw Capture B を SQLite `mode=ro` で開いた結果、transient WAL-index の `database.db-shm` が更新された。`mode=ro` は SHM の byte immutability を保証しなかった。historical DB/WAL/SHM SHA-256 は順に `89cdc9b9e60f98b085355b2b0b8d1af99a78aabb1a4232c436ccd79c4b95266d`、`ed265b89cd85271b0ff4b4454d5ffd3898c850480027ea6b95dd05c2b8100e20`、`84ed9ef262a63a316fdc5e04e2d9ddcdc1081bc6ab9b5f87ae30a6200e5459b3`。現在 DB/WAL は同じ hash、SHM のみ `1ebba14273b922588cf32301a0288638c89f0ae0cbfaaaf3341cd16d4884fefd`。#73 R116 sparse 5 file は全て不変。SHM の変化だけから DB semantic corruption と断定しない。

現在の SHM は `results/colmap/main-front/r116-geometry-validation-v1/incident/current-database.db-shm` に byte copy して保存した。同所の `incident.json` は 2026-09-23 10:49:55 UTC の記録と影響 file・前後 hash を含む。探索範囲 `/home/mtake` の filesystem/既知 archive に旧 SHM hash の exact backup は見つからず、raw を上書きせず historical SHM byte identity を **unavailable** と記録する。DB/WAL から旧 SHM を合成・復元したとは主張しない。

新しい解析コードは raw Capture A/B directory とそれへの symlink を `realpath` 後に SQLite path として拒否し、DB/WAL の filesystem hash を照合してから隔離一時 directory に二つだけコピーする。SQLite は作業コピーのみを開き、作業用 SHM の生成・変化を許す。raw SHM の歴史的 bytes に意味内容解析を依存させない。作業コピー A/B の意味内容比較は #67 記録と完全一致し、camera、image ID/order、keypoint/descriptor rows と blob hash、raw matches、two-view geometry の config/F/E/H/qvec/tvec、rig/frame/auxiliary tables、SQLite metadata を照合した。照合後の raw DB/WAL/現在 SHM hash は全て不変。DB を使った missing-frame support の source label は **semantic inspection working copy derived from intact historical DB + WAL** であり、historical 3-file byte-identical Capture B とは呼ばない。

## Model integrity

116/125 登録、未登録は canonical frame31–34 と frame118–122 の9枚で #73 exact membership と一致。v4 supplementary 5枚は全て登録。共有 camera 1台、16,226 Point3D、camera/pose/Point3D/2D 観測の NaN/Inf なし、quaternion は正規化され rotation は valid、track は reciprocal で missing reference と同一 `(image ID, point2D index)` の重複なし。106 Point3D track には同一画像の**異なる** 2D index が含まれるため、観測数と一意画像数を同義に扱わない。structural integrity violation は見つからなかった。

## Reprojection quality

最終 sparse model の各 Point3D 観測を `SIMPLE_RADIAL` で再投影した56,482件の直接計算値は、mean 1.158 px、median 1.020、p90 2.210、p95 2.594、p99 3.251、max 3.997。`>2 px` は13.84%、`>4 px` と `>8 px` は0%。#73 `model_analyzer` の 1.10702 px は集計定義が異なる二次値で、ここでは直接計算の観測分布を用いる。bins は診断値で pass/fail 境界ではない。

median の高い順は frame48 1.610 px (177 observations)、frame94 1.522 (1,025)、frame85 1.501 (415)。p95 の高い順は frame70 3.520 px (33)、frame71 3.399 (118)、frame73 3.182 (103)。観測数が最少なのは frame74=13、frame35=27、frame113=30、frame117=31、frame75=32。全体の低残差だけで弱い局所 pose を正当化しない。

## Track quality

track length は min 2、median 3、mean 3.481、p90 5、p95 6、max 19。2-view は2,361点 (14.55%) / 4,722 observations。`>=3` 13,865点 (85.45%)、`>=4` 5,588 (34.44%)、`>=6` 1,112 (6.85%)、`>=10` 75 (0.46%)。

## Triangulation geometry

各 Point3D について observing camera への ray の**最大 pairwise 角**を測った。p10=3.10°、p25=7.08°、median=12.29°、p75=20.92°、p90=34.12°。`<1°` 0%、`<2°` 3.85%、`<5°` 16.34%。最大角は一部に良い baseline があれば大きくなる指標で、全ての pair の強度を表さない。弱さは全域支配ではなく、frame75–78 で median 2.0–2.8°、`<5°` の割合 71.9–88.8% と局在する。frame81–84 も median 3.3–3.5°で相対的に弱い。これらの角度 bins だけで成否を決めない。

## Camera trajectory

canonical selection と v4 supplementary の timestamp を統合し、filename や model ID ではなく時刻でソートした。camera-center 1–99 percentile trajectory extent は 11.778 arbitrary SfM units。連続 step は median 0.396 units / extent 比 0.0336、p95 比 0.0904、max 比 0.311。回転は median 5.55°、p95 15.97°、max 80.54°。大半の時間差は0.5秒。MAD ベースの speed / angular-speed flag はそれぞれ 3.206 units/s / 41.91°/s 超を記述的に示し、単独の validity 閾値ではない。

frame29→35 は frame31–34 の欠落に伴う3.0秒差で、1.049 units / 19.26°、時間正規化 speed 0.350 / 6.42°/s。大きな連続距離を欠落 gap の失敗とは判定しない。frame37–40 と v4 supplementary は時系列の滑らかな連結に概ね一致する。最後の登録 frame117 は31 observations、以降5 frame は未登録。

対して通常の0.5秒差で frame70→71 は2.655 units / 80.54°、frame73→74 は1.656 / 45.26°、frame78→79 は3.662 / 72.29°、frame106→107 は2.962 / 67.03°。frame75→76→77→78 の center は各 step `1.3–2.8e-9` units に潰れており、その直後の frame79 へ trajectory extent の31.1% を跳ぶ。これは単なる Sim(3) scale や missing timestamp の影響ではない。元画像の frame70/71 と frame78/79 を直接確認したところ、被写体と背景の見かけの変化はこの巨大回転と整合しにくい。撮影時の実姿勢を測っていないため物理的不可能性とは断定しないが、局所 pose discontinuity として blocking と判断する。

## Intrinsics sanity

`SIMPLE_RADIAL`、2160×3840、focal 3369.585664 px、principal point (1080,1920)、radial k 0.01046898。pinhole 近似 FOV は horizontal 35.54°、vertical 59.35°。#41 の controlled results では focal 約3290–3350 px、k は約−0.026–0.061 だった。今回の値は有限かつ内部的には plausible だが、calibrated ground truth がないため「正しい calibration」とは呼ばない。

## Missing-frame support

intact DB/WAL の隔離コピーに対して raw/verified match と、登録済み画像の Point3D track からの一意な 2D–3D 対応を数えた。COLMAP 4.0.1 の two-view config `2,3,4,5,6,9` を幾何検証済み match として数えた一方、2D–3D support には並進を伴う config `2,3,4,9` のみを用いた。`5`（panoramic）と `6`（planar or panoramic）の match は verified に含めても 2D–3D 対応には算入しない。`8`（multiple）は単一の幾何が定まらないため、この診断の verified/support 集計から除外して件数を別記する。両画像側の DB keypoint index 範囲も検査した。今回の missing 対 registered pair では非並進 config と除外 config はどちらも0件だった。raw match は多くても geometric support が乏しい。

| missing frame | raw matches | verified matches | unique existing Point3D | usable 2D–3D |
| --- | ---: | ---: | ---: | ---: |
| 31 | 1,982 | 0 | 0 | 0 |
| 32 | 3,144 | 45 | 7 | 7 |
| 33 | 1,831 | 21 | 0 | 0 |
| 34 | 2,524 | 49 | 1 | 1 |
| 118 | 3,419 | 73 | 9 | 9 |
| 119 | 2,871 | 0 | 0 | 0 |
| 120 | 2,491 | 0 | 0 | 0 |
| 121 | 2,512 | 30 | 0 | 0 |
| 122 | 3,774 | 45 | 0 | 0 |

9枚は局所 gap と弱い tail の support 不足と整合する。この不足自体を全域破綻とは解釈しない。登録は試していない。

## Spatial sanity

Point3D は全て finite。1–99 percentile bbox は x=`[-2.021,1.906]`, y=`[-0.630,2.506]`, z=`[0.188,3.636]`、full bbox は x=`[-11.985,4.245]`, y=`[-7.945,9.025]`, z=`[-1.800,15.129]`。bbox diagonal は robust=6.096、full=28.948、ratio=4.75。1–99 bbox 外は794点。robust bbox を10³ voxel に分けると上位10 voxel に内部点の23.1% が集まる。full extent は背景点を含み得るため、それだけで failure とはしない。scale は任意であり寸法ではない。

## Cross-run geometry stability

既存 auto R116 8件のみを使用し、共通116 camera center に least-squares Sim(3) を fit した。位置差は deterministic model の1–99 percentile camera extent 11.778 で割った無次元値。rotation は aligned camera-to-world で比較し、forced initial frame59 からの相対回転も world gauge に依存しない確認として計算した。Point3D ID は比較しない。

| auto replay | position median / p95 / max (% extent) | aligned rotation median / p95 (°) | anchor-relative rotation p95 (°) |
| --- | --- | --- | ---: |
| 001 | 5.96 / 17.60 / 29.80 | 11.16 / 72.65 | 78.24 |
| 002 | 10.99 / 21.35 / 23.07 | 17.86 / 55.70 | 70.50 |
| 003 | 2.09 / 10.17 / 28.02 | 3.96 / 36.01 | 34.53 |
| 005 | 1.89 / 10.02 / 18.68 | 2.40 / 42.12 | 44.28 |
| 007 | 4.08 / 9.45 / 35.35 | 6.84 / 34.84 | 35.91 |
| 008 | 4.82 / 10.87 / 19.23 | 9.89 / 38.87 | 39.19 |
| 009 | 1.29 / 9.12 / 24.24 | 1.88 / 35.42 | 36.87 |
| 010 | 4.35 / 14.02 / 21.74 | 6.72 / 51.90 | 50.29 |

focal 差は single 比 −68.50～+10.78 px、radial 差は −0.004516～+0.014127。aligned/anchor-relative の大きな回転差は特に frame70、73–78、107–112 周辺に見られる。同じ membership でも auto arm が単一の近似 camera solution へ収束したとは言えない。これは secondary comparison であり、auto arm の違いを deterministic model 単体の精度証明には用いない。

## Outcome

**Outcome C — significant geometry inconsistency.** Model binary の integrity と全体 reprojection は良好だが、frame75–78 の camera-center collapse、前後の通常時間差における位置・向きの不連続、同領域の弱い triangulation/少数観測、既存 auto R116 との大きな相対 pose 差が同時にある。これらは局所的な blocking sparse geometry anomaly。これは metric/CAD accuracy の判定ではない。

## Dense eligibility

**No.** sparse geometry の blocking anomaly が残り、別 Issue の dense 入力にはまだ使わない。

## Candidate reference status

R116 を `validated M3 sparse candidate / dense-eligible sparse input` に昇格せず、候補 config/manifest は作らない。

## Geometry conclusion

**Outcome C — significant geometry inconsistency. Dense eligibility: No. Candidate promotion: No.** Reprojection error が低くても、frame75–78 の pose と triangulation の局所異常は残る。したがって、低残差だけを sparse geometry の受け入れ根拠にはできない。

## Limitations

物理的な camera pose の ground truth はなく、frame75–78 の姿勢が物理的に不可能とは主張しない。metric scale と CAD 寸法精度も未検証である。auto-thread R116 との比較は二次的な安定性診断であり、異常の正確な下位原因は特定していない。#73 の決定論性は frozen handoff 以降の tested environment に限られ、raw video から sparse までの end-to-end byte 決定論性は示していない。

## Recommended next experiment

**1件のみ:** frame70–79 の既存画像、verified correspondences、Point3D track と camera pose を対応付け、frame75–78 の center collapse とその前後の pose discontinuity の原因を診断する read-only sparse-geometry 実験。#75 では実行しない。mapper tuning、画像追加削除、dense は行わない。

## Validation

ignored `results/colmap/main-front/r116-geometry-validation-v1/` に `analysis.json`、`semantic-recovery.json`、incident evidence、`sparse-points.ply`、3D/top/side trajectory、per-image residual/observation、triangulation angle の PNG を保存した。3D/top/side plot と元画像 frame70/71,78/79 は実見した。PLY の独立した 3D viewer 検査は未実施。raw video SHA-256 は `bcc5ba903eef7774923844faea4ae8a700cec24eb935f3922be3a2e659fa8a4c`、125 input image hash は #73 reference と125/125一致、tracked v1–v4 manifest に差分なし。#73 single sparse 5-file hash は10/10一致。古い #41–#71 ignored output 全ファイルの再 hash は実施していない。

## Tests / static analysis

`PYTHONPATH=. .venv-m3-02/bin/pytest -q` は102件 pass、`.venv-m3-02/bin/python -m compileall -q scripts tests`、変更 file の `.venv-m3-02/bin/ruff check` / `ruff format --check`、`git diff --check` も pass。

## Review

SQLite safety / raw-path guard / provenance wording、photogrammetry / geometry、experiment scope / causal interpretation の3観点で read-only review した。指摘された config 集計の不一致と登録側 keypoint 境界検査を修正し、最終再レビューで BLOCKING / IMPORTANT は残らなかった。

## PR size

変更は解析 script、behavior test、報告文書の3 file、約1,497行。安全保護・幾何解析・検証を単一 Issue にまとめた結果であり、PR gate ではこの結合した変更規模の理由を説明する。
