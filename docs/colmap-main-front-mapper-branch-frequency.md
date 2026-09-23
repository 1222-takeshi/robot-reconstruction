# main-front v4 frozen mapper の分岐頻度（M3-02AB）

Issue #69 は #67 の **同一 frozen pre-mapper Capture B** から、事前固定した20回の fresh mapper-only replay を実施した。#67 の B1/B2 は頻度の分母には含めず、歴史的照合だけに使用した。COLMAP 4.0.1（commit `17cb850`、CUDA build）、seed `20260921`、incremental mapper option、125画像と入力 hash は #67 と一致し、thread option は明示変更していない。feature extraction、matching、画像再抽出、global/sequential mapper、model merger、dense reconstruction は実行していない。

## Frozen source and replay contract

source は ignored `results/colmap/main-front/pre-mapper-handoff-v1/pre-mapper/capture-B/raw/`。開始前と各 replay 前後に次の hash と sidecar presence を検証した。

| artifact | SHA-256 |
| --- | --- |
| `database.db` | `89cdc9b9e60f98b085355b2b0b8d1af99a78aabb1a4232c436ccd79c4b95266d` |
| `database.db-wal` | `ed265b89cd85271b0ff4b4454d5ffd3898c850480027ea6b95dd05c2b8100e20` |
| `database.db-shm` | `84ed9ef262a63a316fdc5e04e2d9ddcdc1081bc6ab9b5f87ae30a6200e5459b3` |

各 replay は raw source から新規 DB/WAL/SHM copy を作り、hash と mtime を照合して mapper を一度だけ実行した。保存先は ignored `results/colmap/main-front/mapper-branch-frequency-v1/`。`source/capture-B-reference.json` に固定20 ID と source/input/COLMAP build を記録し、各 `replays/replay-NNN/` に command、開始終了時刻、wall time、pre/post hash、full mapper log、full initial-pair sequence、sparse model、model-analyzer を保存した。secondary metrics と first 1/2/3 pair の集計は保存済み output から実行後に導出した。`analysis/structural-families.json` に全 family membership、overlap、unregistered set、頻度、sequence 別照合を保存した。source raw は mapper input として直接開かず、hash は終了後も一致した。

実験後監査 `analysis/post-experiment-verification.json` で、v4 manifest SHA-256 `47857fd01f22d70deebb12456cb5332d34c6b6889cf6ffe0518c01f493242d28` が #67 merge commit 時と現在で一致することを確認した。これは20回実行中に config SHA を照合した証跡ではない。実行時には125画像の filename/hash map を毎回照合した。修正後 runner は以後、config SHA も開始時・各 replay 前に fail closed で照合する。

## Structural families

family は model directory 番号と独立に、各 model の正確な画像集合、全 overlap 集合、unregistered 集合の hash で分類した。登録画像数だけや model size だけでは同一 family としない。

| family | fresh count | fraction | model sizes | largest | unique registered | overlap |
| --- | ---: | ---: | --- | ---: | ---: | --- |
| F1 | 17/20 | 0.85 | 40 / 48 / 67 | 67 | 115 | 20枚 + 20枚 |
| F2 | 1/20 | 0.05 | 116 | 116 | 116 | なし |
| F3 | 2/20 | 0.10 | 40 / 95 | 95 | 115 | 前方20枚 |

F1 は #67 B1 の exact membership と一致する。F3 の40枚モデルは F1 の40枚モデルと一致し、F1 の48枚・67枚モデルはいずれも F3 の95枚モデルに含まれる。F3 の前方 overlap 20枚は F1 と同一だが、F1 に存在する frame47--66 の別の20枚 overlap はない。F1/F3 の未登録10枚は同一。F2 は未登録9枚で、canonical frame117 が登録される。全 member 名は ignored family summary に保存した。この表の fraction は今回の machine/build/configuration 下の経験頻度であり、COLMAP 一般の確率ではない。

## Initial-pair association

全20 replay の complete sequence は各 `summary.json` と `analysis/structural-families.json` に保存した。重複試行された pair も省略していない。14種類の complete sequence があり、同一 complete sequence が異なる family を生んだ例は、この20回ではなかった。一方、異なる sequence が同じ F1/F3 family を生んだ。analysis JSON は first 1/2/3 pair の grouping も保存する。

| family | first pair | second pair の観測 | sequence length |
| --- | --- | --- | --- |
| F1（17回） | 全て #23/#27 | #56/#54 または #59/#58 | 8–9 |
| F2（1回） | #59/#54 | #115/#116 | 6 |
| F3（2回） | #22/#20 または #23/#27 | #81/#93 または #80/#93 | 7 |

F1 と F3 の双方に first pair #23/#27 があるため、**最初の pair 単独では family を分離できない**。その共通 first-pair 例（F1 replay-001、F3 replay-010）は、現在の log で観測できる初回の event difference が次の initial pair（#56/#54 と #80/#93）である。F2 は first pair から異なる。ログは各モデルの成功/破棄と initial-pair attempt を含むが、失敗した再試行も含むため、全 pair を結果モデルへ一対一に割り当てる証拠とは扱わない。initial-pair 列との**関連**はあるが、pair 選択が構造を引き起こしたとは断定しない。

## 115 / 116 interpretation

#67 B2 の115-image single model は今回再出現しなかった。F2 の116-image single model の exact membership は #63 Run 2 の116-image model と一致し、#67 B2 より canonical frame111 が1枚多い。ただし同じ frozen Capture B からの116枚は20回中1回であり、反復再現された structural family とは主張しない。歴史的 #63 の source handoff は保存されていない。頻度や membership 一致だけで geometry の正しさ、baseline promotion、dense reconstruction 適格性を認めない。

## Outcome and limitation

**Outcome B**。F1 が17回、F3 が2回、同一 frozen source から複数回出現した。mapper の structural nondeterminism は、この handoff と環境で反復観測できる。F2 は1回だけで、単一モデル branch の安定頻度や初期 pair pattern の再現性は不明。最初の観測可能な F1/F3 分岐は、共通 first pair の後の次 model initial pair であるが、より前の内部状態変化は現行 log から識別できない。#67 と今回の実測20回は thread 関連環境変数と CPU affinity を実行時に保存していないため、その厳密な同一性は証明できない。今回の command は #67 と同じく thread option を明示していない。修正後 runner は今後の実行でこれらを記録するが、今回の歴史的証跡へ遡及適用しない。

次の方向は一つだけ: **共通 first pair の後の第二 initial-pair branch を対象とした controlled initial-pair experiment** を別 Issue で設計する。今回、介入やパラメータ変更は行っていない。

## Validation

raw video、prepared data、canonical selection、v1--v4 manifests、#41/#53/#55/#57/#59/#61/#63/#65 artifacts を変更していない。#67 raw Capture A/B も変更していない。新規 generated artifact は専用 ignored hierarchy のみである。
