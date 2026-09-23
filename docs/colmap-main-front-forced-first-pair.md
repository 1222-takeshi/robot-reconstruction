# #71 M3: 第一 initial pair の制御介入

## 目的と固定契約

#69 の「#59/#54 から単一大モデル」という関連を、同じ #67 frozen Capture B への stock COLMAP mapper-only 介入で検証した。新規20回を観測前に P23 10回・P59 10回と固定した。両 arm の差は `Mapper.init_image_id1/2` の `23/27` と `59/54` だけで、両 arm とも `Mapper.multiple_models=0` として第一再構成だけを保存した。feature extraction、matching、第二モデルの pair 制御、COLMAP patch、dense は行っていない。

入力は `results/colmap/main-front/pre-mapper-handoff-v1/pre-mapper/capture-B/raw/` の DB `89cdc9b9e60f98b085355b2b0b8d1af99a78aabb1a4232c436ccd79c4b95266d`、WAL `ed265b89cd85271b0ff4b4454d5ffd3898c850480027ea6b95dd05c2b8100e20`、SHM `84ed9ef262a63a316fdc5e04e2d9ddcdc1081bc6ab9b5f87ae30a6200e5459b3`。SQLite を開いたのは raw ではなく、ID 照合専用コピーである。ID #23=`frame_000023_t000013_000000.jpg`、#27=`frame_000027_t000015_000000.jpg`、#59=`frame_000059_t000031_000000.jpg`、#54=`frame_000057_t000030_000000.jpg` と照合した。各回は raw から新しい DB/WAL/SHM copy を作り、sidecar presence/hash、v4 config hash、125画像の filename/hash map、build/environment を検証して mapper を一度だけ実行した。pre/post mapper hash は別フィールドで保存した。

インストール済み COLMAP 4.0.1 CUDA binary は commit `17cb850372452b8a662ab26173c390ee612a970d`、SHA-256 `28ae03c391f83a1043c830f05cbff7c9421f43d90621be502b5e389cca1975dd`。`colmap mapper --help` で3 option を確認した。exact source の `incremental_pipeline.cc` では指定 pair は `InitializeReconstruction` に入り、`multiple_models=false` は成功した第一モデルの後に continuation を停止する。第一モデル内の登録・BA の分岐条件には使われない。初期化失敗時の緩和試行は別途注意が必要だが、今回の20回はすべて指定 pair で初期化に成功した。

seed は `--default_random_seed 20260921` と `--Mapper.random_seed 20260921`。その他 mapper option は #67 の command を継承した。`Mapper.num_threads` は stock default `-1`（明示変更なし）。`OMP_NUM_THREADS`、`OPENBLAS_NUM_THREADS`、`MKL_NUM_THREADS`、`NUMEXPR_NUM_THREADS` は unset、CPU affinity は CPU 0–27、CPU は Intel Core i7-14700F、GPU は NVIDIA RTX 4070 SUPER、driver は 596.21、hostname は `takeshimiura`。CUDA 環境変数は unset。環境値は実行中に各回再照合した。結果は ignored `results/colmap/main-front/forced-first-pair-v1/` に保存した。

## 第一モデルの family と経験頻度

family は model directory 名や枚数ではなく、125画像の固定集合内の exact registered/unregistered membership で分けた。下表の `cNNN` は frozen manifest 内の canonical `frame_000NNN_t...jpg` を表す。各 family の完全な filename 集合と SHA signature は ignored `analysis/arm-comparison.json` に保存した。P59-F5 の未登録集合は `c031–c034,c118–c122`。他の P59 family の「追加未登録」は P59-F5 と比較した差であり、これを足せば各 family の exact membership になる。

| arm / family | replay | count | 第一モデル | exact membership の指定 |
| --- | --- | ---: | ---: | --- |
| P23-F1 | 001–010 | 10/10 | 40 | #69 F1 の40枚第一モデルと完全一致 |
| P59-F1 | 003 | 1/10 | 101 | P59-F5 から `c096–c106,c113,c114,c116,c117` を除く |
| P59-F2 | 001 | 1/10 | 114 | P59-F5 から `c071,c075` を除く |
| P59-F3 | 002 | 1/10 | 100 | P59-F5 から `c096–c107,c113,c114,c116,c117` を除く |
| P59-F4 | 008 | 1/10 | 115 | P59-F5 から `c078` を除く |
| P59-F5 | 004–007,009–010 | 6/10 | 116 | #69 F2 の116枚と完全一致 |

全 family で frame38/39/40 は第一モデルに存在する。P23 は v4 supplementary 5枚中4枚、P59 は全 family で5枚を登録した。各 replay の command、pre/post DB・sidecar hash、initial pair、登録イベント、model analyzer の points/observations/track length/reprojection error/intrinsics、sparse output は専用 ignored directory に保存した。上の fraction はこの machine/build/configuration の経験値であり、COLMAP 一般の確率ではない。10回/arm で形式的な有意性は主張しない。

## arm 比較と歴史的115/116枚

P23 は 40 枚の同一集合を10/10で再現した。P59 は100–116枚へ成長し、116枚の exact membership が6/10で再現した。したがって初期 pair の強制は、この固定 handoff で第一モデルの成長を大きく変えた。一方 P59 内にも5つの exact family があり、初期 pair だけでは結果を決定しない。

#67 B2 の115枚集合は再現しなかった。#69 F2 の116枚は #67 B2 に `frame_000111_t000057_000000.jpg` を加えた集合である。今回の P59-F4 は同じ115枚という枚数でも、#69 F2 から `frame_000078_t000040_500000.jpg` を除いた集合で、#67 B2 に対して frame111 を追加・frame78 を除外している。P59-F5 は #69 F2 と exact match であり、「forced #59/#54 第一 pair から同一116枚集合を反復再現した」とは言える。ただし geometry の正しさ、dense 適格性、baseline 昇格は検証していない。

## 登録順と最初の可観測差

ログの全20回で初期 pair は指定どおり1組だけ。P23 は後続の登録試行列・成功試行列も10回で一致した。P59 は後続列が10通りあり、成功試行列の最初の72件と試行列の最初の74件までは共通、その次から分岐した。例として P59 replay-002（100枚）と replay-004（116枚）は試行列の0始まり index 74 で #108 対 #109、成功試行列の index 72 で #69 対 #86 となる。ログの `Could not register` を除いたものを「成功試行」としており、後日の de-registration を反映した最終順序とは同一視しない。ここから言えるのは、同じ強制 initial pair の後にも登録過程の差が観測でき、最終 membership と関連することまでである。後段のどの内部判断が原因かは未確定。

## 診断・限界・次の一方向

**Outcome B — first pair influential but insufficient**。#59/#54 の介入は P23 の40枚に対して大きい第一モデルを反復生み、歴史的116枚集合を6回再現した。しかし P59 内で100/101/114/別の115/116枚へ分岐したため、後段 mapper nondeterminism が残る。第一 pair の介入効果と、後段の登録順との関連を区別する。#69 は multiple-model 実行、今回は first-model-only であり、両者の全体構造を直接同条件比較しない。

次は **post-initial-pair の画像登録順・モデル成長が分岐する箇所の最小限の instrumentation** を別 Issue として検討する。ここでは実行しない。大モデルの geometry validation や dense へは進まない。
