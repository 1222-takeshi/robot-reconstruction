# #81 M3: deterministic R116 mapper stage trace

## Project position

#73 の deterministic R116 は #75 で dense-ineligible、#77 で final pose と verified pairwise image evidence の不整合が確認された。#79 は機械可読 provenance label のみを訂正した。#81 は観測専用 trace で最初の measurable stage boundary を調べる。再構成の修正、feature extraction、matching、dense は実施しない。

## Exact COLMAP source and instrumentation

Upstream は COLMAP 4.0.1 commit `17cb850372452b8a662ab26173c390ee612a970d`、clean tree `a27012c8ebb3d122ac30780501118b5445bbfd9c`。別 clone の変更は [`tools/colmap-patches/4.0.1-stage-trace.patch`](../tools/colmap-patches/4.0.1-stage-trace.patch) のみ（SHA-256 `ba4acef2596f771248d03fbb338de6f4e101a0596ccabf7e40b7f595a09f2cec`）。この exact-commit patch は `git apply --unidiff-zero` で適用する。stock source/binary は変更していない。

Exact source の `src/colmap/controllers/incremental_pipeline.cc` では、`RegisterNextImage` 成功（旧 544行）→ `TriangulateImage`（571行）→ `IterativeLocalRefinement`（573–578行）→ 条件付き `IterativeGlobalRefinement`（580–585行）。登録失敗後の retry global（613行）と終端 conditional global（625行）も別の `reason` で trace した。初期ペアは `InitializeReconstruction`（401–425行）の独立経路で、initial BA/normalization/filter を経た状態を `post_initialization` とした。成功モデルは `UpdatePoint3DErrors`、`EndReconstruction`、rig-scale alignment（約709–713行）を通り、`final` はその後に取得した。global wrapper は iterative global refinement **と** `FilterFrames` を含むため、この checkpoint は wrapper 全体の境界であり BA 内部 iteration の境界ではない。

各 checkpoint は event index、stage/reason、trigger ID/filename、登録 ID 集合、Point3D 数、frame68–81 の WXYZ world-to-camera qvec・tvec・center・camera params・Point3D observations を read-only で記録する。小さな JSONL record をメモリに集め、最初の成功モデルの終わりに一度だけ書き出す。RANSAC inlier 数は `RegisterNextImage` 内部に閉じているため取得していない。post_register は RANSAC 直後ではなく、pose refinement と track continuation を含め `RegisterNextImage` が成功を返した直後である。

Separate build: `/home/mtake/.local/opt/colmap-4.0.1-stage-trace/install/bin/colmap`、SHA-256 `f1b8e49316fad76f25d7a0789def8d1ac674484366aee1513f9579b063c6c0e8`。stock binary SHA-256 `28ae03c391f83a1043c830f05cbff7c9421f43d90621be502b5e389cca1975dd`。GNU C++ 13.4.0、CUDA 12.6.85 / arch 89、Release、CUDA/GUI ON、tests OFF。C/C++ と linker flags は stock CMake cache と同値にした。install prefix と source/build directory だけ別。

## Frozen input and non-perturbation gate

実行コマンドは #73 single-thread と同じ seed `20260921`、forced pair `#59/#54`、`Mapper.multiple_models=0`、`Mapper.num_threads=1`、同じ BA/intrinsics mapper options、125-image v4 input。唯一の実行差は binary と隔離 working/output path、観測用環境変数 `COLMAP_STAGE_TRACE_PATH`。raw Capture B の DB+WAL は filesystem hash 検証後に各 run の新規 working directory へコピーし、raw SQLite path は開かない。historical SHM はコピーも復元もしていない。

事前指定した2回の traced replay はともに #73 の `cameras.bin`、`images.bin`、`points3D.bin`、`frames.bin`、`rigs.bin` と SHA-256 が**全件一致**した。#73 と traced 2件の登録試行順137件、成功順114件も一致。したがって、この観測ビルドは少なくとも最終 deterministic sparse を変えていない。bitwise 一致は instrumentation が全中間状態を完全に非摂動にした証明ではないが、必須の妥当性ゲートを満たす。

## Trace reproducibility

各 run は413 event：初期化1、成功登録の post_register / post_triangulate / post_local_refinement 各114、global pre/post 各34、post_submodel 1、final 1。2つの JSONL は SHA-256 `59d4c25fe7c350270cc87eb4073a481ab2eec2717393e42c3c73f0e817f1dc61` で byte-identical。event sequence と数値状態は同一。ignored artifacts は `results/colmap/main-front/mapper-stage-trace-v1/` にある。

## Offline comparison policy

#77/#79 の `intrinsics_conditioned_8point_E_from_verified_matches` を再利用し、既存 verified matches と最終 R116 SIMPLE_RADIAL intrinsics から fixed E fit を一度だけ作った。13 pair の E-fit 回転角・Sampson p50/p90/p95 が #77 ignored JSON と `1e-8` 以下で一致することを先に確認。各 stage では pose のみを差し替え、pairwise reference・verified correspondences・undistorted normalized coordinates は固定した。reported Sampson はこの**最終 intrinsics 固定**座標による近似 px 指標で、段階ごとに intrinsics が異なるため当時の calibrated residual ではない。DB F から pose は作らない。pairwise E は ground truth ではない。

## Stage chronology and local pose transitions

登録順の重要部分：frame77 event251、frame75 event254、frame76 event257 → global event260/261 → frame78 event262、frame74 event265、frame73 event268、frame72 event271。後段で frame79 event375、frame70 event378、frame71 event386 が登録された。番号は source timestamp 順ではなく mapper event index。triangulation の直後は、主要 pair の pose 値を変えていなかった。

| pair | first joint post_register | later boundary | final |
| --- | --- | --- | --- |
| 70→71 | event386: 回転差69.11°、Sampson p50 266.84 px | retry global 407→408: 71.70→78.12° | 80.71°、309.27 px |
| 73→74 | event268: 12.05°、48.30 px | local event270: 9.27°、11.39 px。retry global 407→408: 10.92→24.77°、16.19→35.56 px。final global 409→410: 24.77→52.41°、35.56→114.97 px | 52.41°、114.97 px |
| 78→79 | event375: 71.30°、47.92 px | conditional global 381→382: 71.13→61.17° | 72.95°、52.40 px |

比較基準の #77 pairwise E-fit 回転は70→71=2.43°、73→74=7.53°、78→79=5.12°。E-fit 自体の median residual は順に39.27、4.21、15.26 pxであり、とくに70→71/78→79 は精密な相対姿勢基準ではない。context の 68→69、79→80、80→81 は first joint 回転差0.51°、0.24°、0.52°、Sampson p50 約1 px。71→72と72→73には登録直後の一時的差（11.46°/26.49 px、7.86°/38.86 px）があり、後に final 0.24°/1.79 px、0.66°/1.02 pxへ改善した。従って73→74の登録直後12.05°だけで「最終的な重大不整合は登録時に確定」とはしない。

## frame75–78 collapse evolution

frame75 登録時（event254）の frame75–77 既存2中心間距離は0.33059 SfM units、直後の local refinement（event256）で0.00379へ縮小。frame76 登録後（event257）の 75–77 3中心 diameter は0.00379、local 後（event259）は0.01391。最初の global 境界 event260→261 では3中心 diameter が0.01391→`3.88e-5`、同一 checkpoint の local context extent に対する比が0.00470→`1.28e-5`に縮小した。同じ境界の control 68–69 距離は0.28434→0.28391でほぼ一定であり、この収束は単純な全体 Sim(3) 正規化だけでは説明しにくい。これは global wrapper をまたぐ**観測上の変化**であり、BA 内部のどの操作が原因かまでは分からない。

frame78 の post_register（event262）で4中心 diameter `5.41e-5`、直後の local refinement（event264）で `3.85e-8`、final で `5.34e-9`。つまり collapse は単一境界だけで始まったのではなく、最初の frame75 local、最初の global、frame78 local を通じて進んだ。数値は任意の SfM scale であり、物理カメラ移動量や不可能性を意味しない。

## Outcome and next experiment

**Outcome D — mixed stages.** 70→71 と78→79の最終級の大きな pairwise 不一致は、各 pair が初めて揃う `post_register` ですでに存在した。一方73→74は登録直後に一定の差があるが local refinement で改善し、終盤の2つの measured global 境界で最終的な大差に増加した。75–78 center collapse は local と global の複数境界にまたがる。1つの下位原因や BA causal attribution は未確定。R116 の dense eligibility は引き続き No、candidate promotion もしない。

推奨する次の実験は**1件だけ**：frame79 の `post_register` に対する 2D–3D correspondence / absolute-pose inlier support の制御された診断。大きな pairwise 不一致が登録時点ですでに現れる最初の明瞭な pair（78→79）について、入力対応と pose-estimation 内部の支持を狭く測る。#81 では実行しない。

## Artifact safety and limitations

Capture B DB/WAL/current incident SHM と #73 representative sparse 5ファイルは実行前後で同一 SHA-256。raw Capture A/B SQLite は直接開かず、#75 の realpath/symlink fail-closed と隔離 DB+WAL copy を使用した。#67 historical SHM の byte identity は失われたままで、3-file historical identity は主張しない。新規 DB、trace、sparse、plots は全て Git ignored。物理 pose ground truth、metric scale、CAD 寸法精度は無い。trace は mapper stage 境界の関連付けを示すが、RANSAC・local BA・global BA の内部因果機構を特定しない。

## 目的

#77 は final R116 が pairwise image evidence と矛盾することを示したが、その不整合が absolute-pose registration、local triangulation/refinement、global refinement のどこで初めて現れるかは未特定だった。この Issue は exact deterministic #73 reconstruction に観測専用 trace を追加し、最初の measurable stage boundary を特定するためのもの。
