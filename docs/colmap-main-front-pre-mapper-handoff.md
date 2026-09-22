# main-front v4 pre-mapper handoff capture（M3-02AA）

Issue #67 は #63 の structural divergence を、feature/matching 完了後・incremental mapper 開始前の SQLite handoff から再検証した。v4 manifest、125 input（canonical 120 + supplementary 5）、seed `20260921`、COLMAP 4.0.1 (`17cb850`、CUDA build)、GPU SIFT exhaustive matcher、`SIMPLE_RADIAL`、shared intrinsics、incremental mapper option は #63 と同一である。画像、video、manifest、thread count、SIFT/matcher/mapper parameter は変更せず、global/sequential mapper、model merger、dense reconstruction は実行していない。

## Capture contract

各 fresh upstream run は canonical baseline DB の isolated copy/reset 後、v4 supplementary だけを feature extraction し、exhaustive matching が正常終了した瞬間に停止した。mapper は raw capture 完了まで起動していない。source DB を SQLite で開く前に filesystem copy で `database.db` と発見した全 sidecar を `pre-mapper/capture-{A,B}/raw/` に保存した。raw capture は mapper input にせず、inspection は別の `inspect-copy/` に対する read-only query のみで行った。checkpoint と VACUUM は実行していない。

結果は Git ignore の `results/colmap/main-front/pre-mapper-handoff-v1/` に隔離した。`comparisons/pre-mapper-comparison.json` は byte/semantic 比較、`comparisons/replays.json` は各 replay の exact model membership、registered/unregistered set、overlap、hash、command、initial-pair sequence、runtime を保存する。raw capture は runner が既存 directory を拒否するため上書きできない。

## Fresh upstream captures

| capture | DB SHA-256 / size | WAL SHA-256 / size | SHM SHA-256 / size | SQLite state |
| --- | --- | --- | --- | --- |
| A | `8f1f0e299dd61d3197e43628728890d89a885267ce889b03fb8c55f6430e32eb` / 133,468,160 | `589e5b4680e7211be158a6ee2deb1ecb306f2472fdfa33165d4938b98faf503e` / 4,750,392 | `894c396ee5c51dc685f9eb62f1c72b56950d7e5d2ef0f3783fd4cb6d11a614cf` / 32,768 | WAL, page count 32,621 |
| B | `89cdc9b9e60f98b085355b2b0b8d1af99a78aabb1a4232c436ccd79c4b95266d` / 133,464,064 | `ed265b89cd85271b0ff4b4454d5ffd3898c850480027ea6b95dd05c2b8100e20` / 4,750,392 | `84ed9ef262a63a316fdc5e04e2d9ddcdc1081bc6ab9b5f87ae30a6200e5459b3` / 32,768 | WAL, page count 32,634 |

両方とも `journal_mode=wal`、page size 4,096、freelist 0、schema version 1、user version 4000100 である。WAL checkpoint を誘発する inspection は実行していない。

## A vs B pre-mapper comparison

byte-identical ではない。DB/WAL/SHM hash は全て異なり、DB size と page count も異なる。一方 semantic comparison は全項目で一致した。cameras 1、images/frames/frame_data/keypoints/descriptors 各125、rigs 1、matches/two_view_geometries 各7,750 であり、image ID/order、camera mapping、rig_sensors/pose_priors、feature/descriptor blob hash、raw/inlier matches、config、F/E/H/qvec/tvec まで changed/only-one-side は 0 である。従って mapper-relevant semantic difference の最初の観測点はない。物理 SQLite handoff difference はあるが、これだけを原因とは解釈しない。

## Frozen mapper replays

各 replay は対応する raw source と完全一致する DB/WAL/SHM copy を新規作成してから実行し、mapper 後 DB を別 replay に再利用していない。mapper 終了後の working copy は全 replay で DB のみとなったが、source raw capture の hash/sidecar state は実行前後で不変である。

| replay | unique registered | model sizes | largest | overlap | frame38/39/40 | supplementary | initial pair sequence（先頭） |
| --- | ---: | --- | ---: | --- | --- | --- | --- |
| A1 | 115 | 40 / 48 / 67 | 67 | 20 + 20 | すべて model 0/1 | 19.9/21.1/21.3/21.9 は 0/1、23.9 は 1 | 23/27, 59/58, 81/93 |
| A2 | 115 | 40 / 48 / 67 | 67 | 20 + 20 | すべて model 0/1 | 同上 | 23/27, 56/54, 81/93 |
| B1 | 115 | 40 / 48 / 67 | 67 | 20 + 20 | すべて model 0/1 | 同上 | 23/27, 59/58, 81/93 |
| B2 | 115 | 115 | 115 | なし | すべて model 0 | 全5枚 model 0 | 59/54, 115/116, 115/116 |

A1/A2/B1 の model membership は一致する。二つの overlap は前方 20枚（frame38--40 と 19.9/21.1/21.3/21.9 を含む）および frame47--66 の20枚である。B2 は同じ115 unique registered images を一つの115-image model に登録し、この分割/overlap structure を再現しなかった。B2 の exact 115-image membership、ならびに全 replay の unregistered set と secondary model-analyzer output は上記 ignored evidence に保存している。

## First divergence and diagnosis

最初の persistent/measurable difference は、Capture B の byte-identical DB/WAL/SHM copy からの mapper execution である。B1 と B2 は pre-mapper hash と sidecar manifest が完全一致し、semantic pre-mapper state も同一であるにもかかわらず、40/48/67（overlapあり）と115（overlapなし）へ分岐した。initial-pair sequence も異なる。

**Outcome B — mapper nondeterminism** と分類する。A/B の physical SQLite state は異なるが、semantic state は同一であり、その physical difference への再現可能な依存は測定していないため Outcome C とはしない。

## 116-image model

116-image model は出現しなかった。B2 の115-image single model は同一 frozen B handoff から B1 に再現していないため、reference に昇格しない。geometry の正しさも主張しない。

## Limitation and next experiment

この測定は frozen Capture B からの mapper structural nondeterminism を示すが、COLMAP 内部のどの scheduling/randomness source かは特定しない。次の実験方向は一つだけとする: **同一 frozen B handoff から mapper-only replay を追加して structural output の頻度と initial-pair branch を測定する**。この Issue では実行しない。

## Validation

raw video、prepared data、canonical selection、v1--v4 manifest、#41/#53/#55/#57/#59/#61/#63/#65 artifact は変更していない。新規 DB、WAL/SHM、log、sparse model は上記 ignored directory のみである。
