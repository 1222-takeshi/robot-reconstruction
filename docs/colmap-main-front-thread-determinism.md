# #73 M3: forced-P59 第一モデルへの thread-count 介入

## 目的・source-level 前提

#71 では同じ frozen Capture B・強制 first pair #59/#54・first-model-only の10回で5つの exact membership（100/101/114/115/116枚）が生じた。この Issue は stock COLMAP 4.0.1 の `Mapper.num_threads=-1` と `1` を、同じ時期の交互 replay で直接比較する。COLMAP 実装、入力、seed、初期 pair、幾何設定、環境変数は変更しない。

exact source commit `17cb850372452b8a662ab26173c390ee612a970d` とインストール済み CLI を確認した。`IncrementalPipelineOptions::Mapper()` は `num_threads` を `IncrementalMapper::Options` へ伝播する（`incremental_pipeline.cc:130-145`）。local/global BA の Ceres solver もそれぞれ同値を受ける（同:158-186,190-223）。中央カメラの `RegisterNextImage` は absolute pose RANSAC が明示的に single-threaded で、`Mapper.random_seed` が RANSAC seed に渡る（`incremental_mapper.cc:307-315`）。したがって、この介入の結果を特定の Ceres reduction や RANSAC の機構に直結させない。

今後の診断の動機として、`FindNextImages` は score で並べるが同点時に image ID を明示的な tie-break に使わない（`incremental_mapper_impl.cc:70-82,341-379`）。local bundle 候補も shared-observation count で sort される（同:410-419）。`Reconstruction` は `std::unordered_map` に画像等を保持する（`reconstruction.h:88-94,291-295`）。これらは観測された変動の原因と確認されたわけではない。本 Issue で C++ tracing や algorithm の変更は行わない。

## 固定実験契約

使用 source は #67 Capture B raw の DB `89cdc9b9e60f98b085355b2b0b8d1af99a78aabb1a4232c436ccd79c4b95266d`、WAL `ed265b89cd85271b0ff4b4454d5ffd3898c850480027ea6b95dd05c2b8100e20`、SHM `84ed9ef262a63a316fdc5e04e2d9ddcdc1081bc6ab9b5f87ae30a6200e5459b3`。binary SHA-256 は `28ae03c391f83a1043c830f05cbff7c9421f43d90621be502b5e389cca1975dd`。v4 config、125画像の filename→SHA-256 map、sidecar state、binary/environment を開始時と各 replay 前に照合する。raw source は SQLite で開かず、mapper は必ず新規の byte-identical working copy から一度だけ実行する。

両 arm は #59=`frame_000059_t000031_000000.jpg`、#54=`frame_000057_t000030_000000.jpg` の指定 pair、`Mapper.multiple_models=0`、`--default_random_seed 20260921`、`--Mapper.random_seed 20260921`、同一 mapper options。唯一の意図した CLI 差分は `--Mapper.num_threads -1`（auto）と `--Mapper.num_threads 1`（single）である。実行前に `auto-001 → single-001 → … → auto-010 → single-010` を固定し、ignored `results/colmap/main-front/thread-determinism-v1/source/capture-B-reference.json` に保存した。historical #71 は参照のみで新規 control の分母に入れない。

環境変数 `OMP_NUM_THREADS`、`OPENBLAS_NUM_THREADS`、`MKL_NUM_THREADS`、`NUMEXPR_NUM_THREADS` は unset のまま、CPU affinity は0–27。hostname/CPU/GPU/driver/CUDA 環境と binary hash は replay ごとに再照合・保存する。変更したのは `Mapper.num_threads` だけであり、thread 関連の他の変数を arm 間で調整していない。

## exact family と頻度

20回は固定順で全件完了した。family は単一第一モデルの正確な registered/unregistered filename 集合で定義し、model directory 名や枚数だけでは同一視しない。歴史的 #69 F2 は family label を明示して選び、#67 B2 とともに directory 番号に依存しない単一 sparse model 読み取りで exact membership を照合した。下表の `cNNN` は frozen 125画像 manifest 中の canonical `frame_000NNN_t...jpg` を表す。116枚集合 **R116** は125画像から `c031–c034,c118–c122` の9枚を除いた集合。101枚集合 **R101** は R116 からさらに `c096–c106,c113,c114,c116,c117` の15枚を除いた集合。全 filename、signature、replay ID は ignored `analysis/arm-comparison.json` に保存した。

| arm / family | replay | count | fraction | 第一モデル | exact historical match |
| --- | --- | ---: | ---: | ---: | --- |
| AUTO-F1 = R101 | 004,006 | 2/10 | 0.20 | 101 | #71 P59-F1 |
| AUTO-F2 = R116 | 001–003,005,007–010 | 8/10 | 0.80 | 116 | #71 P59-F5 = #69 F2 |
| ST-F1 = R116 | 001–010 | 10/10 | 1.00 | 116 | #71 P59-F5 = #69 F2 |

全 replay で frame38/39/40 と v4 supplementary 5枚は第一モデルに登録された。#67 B2 の歴史的115枚と exact match した replay はない。#71 P59-F2（114）、P59-F3（100）、P59-F4（別の115）も今回現れなかった。これらの経験頻度はこの machine/build/configuration に限り、10回/arm から普遍的確率や形式的な有意性を主張しない。

## 登録順と最初の可観測差

全20回の initial-pair sequence は指定どおり `[[59,54]]` の1組。auto の登録試行列は10通りで、最初の75件（0始まり index 0–74）が共通。成功登録試行列も10通りで、最初の72件（同 index 0–71）が共通だった。次の成功試行候補は #69、#86、#109 に分かれるが、その値だけで R101/R116 は分離しない。#71 P59 の成功列も最初の72件が共通で、今回の auto 観測と整合する。

single の登録試行列は全10回で137件が完全一致、成功登録試行列も114件が完全一致した。ログの `Could not register` を除いた列を「成功試行」とし、後日の de-registration を反映した最終 registration order と混同しない。auto の最初の可観測差は同じ強制 pair の後、73番目の成功試行／76番目の登録試行である。どの内部判断がそれを生んだかは本実験では識別していない。

## 数値再現性と因果的解釈

同一 R116 membership でも auto の8回では model analyzer の points、observations、mean track length、reprojection error、focal、radial が各8通りあった。points は15,629–16,872、observations は54,467–59,836。auto の R101 2回もこれらの数値は異なる。single の R116 10回は points=16,226、observations=56,482、mean track length=3.480956、mean reprojection error=1.10702 px、focal=3369.5856641726355、radial=0.010468976517771898 で一致した。さらに single の `cameras.bin`、`images.bin`、`points3D.bin`、`frames.bin`、`rigs.bin` は各10回の SHA-256 がそれぞれ1種類で、保存された sparse binary も byte-identical だった。二次数値は structural family 定義には用いていない。

**Outcome A — tested environment で観測された構造変動は `Mapper.num_threads=1` の設定で消失した。** 新規 auto 対照群は exact R101/R116 の2 family に分岐した一方、single は exact R116 10/10 だった。これにより thread-count-dependent な実行は #71 の post-initial-pair 変動への主要な因果的寄与を持つと判断する。ただし `Mapper.num_threads` は mapper と BA の複数経路に作用するため、COLMAP multithreading 一般や特定の Ceres reduction/order を根本原因とは断定しない。

single の R116 は **candidate reproducible sparse configuration** に留める。geometry の正しさ、CAD 参照精度、dense 適格性は未検証であり、main baseline へ昇格しない。次の一方向は、この反復再現された116枚 sparse model の **geometry validation** を別 Issue で行うこと。ここでは実行しない。

## 証拠・限界

各 replay の command、seed、開始/終了時刻、wall time、environment、pre/post DB/WAL/SHM hash、mapper log、exact membership、登録列、model analyzer、sparse output は ignored `results/colmap/main-front/thread-determinism-v1/` に隔離した。CPU は Intel Core i7-14700F、GPU は RTX 4070 SUPER、driver は596.21、hostname は `takeshimiura`。実行中に読んだ GPU 使用量は1,102/12,282 MiB、utilization 3% の一時点のみで、peak VRAM は測定していない。結果はこの固定環境での20回に限る。温度、他プロセス負荷、低レベルの並列実行順は独立に固定・計測していない。
