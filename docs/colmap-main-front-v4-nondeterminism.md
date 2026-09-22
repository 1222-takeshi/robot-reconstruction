# main-front v4 pipeline の残留非決定性診断（M3-02Z）

Issue #65 は #63 の v4 input が、明示的 seed `20260921` にもかかわらず Run 1（40 / 48 / 67）と Run 2（16 / 116）へ構造分岐した原因を、既存 artifact と frozen-database mapper replay で局所化する diagnostic である。画像、manifest、SIFT、matcher、camera、mapper option、GPU/CPU mode、thread count は変更していない。model merger、global/sequential mapper、dense reconstruction は実行していない。

## #63 Run 1 / Run 2 の入力

両 run は 125 filename、125 個の unique-content SHA-256、同一 filename→hash map、seed `20260921` を記録している。COLMAP は `4.0.1`、commit `17cb850`、CUDA build である。feature extraction、exhaustive matching、two-view geometry、mapper の記録済み command は database/output path を除き一致する。

final database file の SHA-256 は異なる。

| database | SHA-256 |
| --- | --- |
| #63 Run 1 | `39b965b18fd8ffd84e2709fb5407ef8baa4f6a747b0729cd850f9a01c21340cf` |
| #63 Run 2 | `5926510d6c10184df28cac7e4512f5fefbfbb026b56da3c96a9fb11a2eec0767` |

これは mapper 実行後の SQLite file hash であり、semantic difference の証拠とは扱わない。

## Database semantic comparison

| state | Run 1 | Run 2 | semantic difference |
| --- | ---: | ---: | --- |
| cameras | 1 | 1 | なし。ID、model、size、params、prior focal が一致 |
| images | 125 | 125 | なし。filename、camera ID、image ID/order が全 125 一致 |
| rigs | 1 | 1 | なし。rig ID と reference sensor が一致 |
| frames / frame_data | 125 / 125 | 125 / 125 | なし。frame/sensor mapping が一致 |
| rig_sensors / pose_priors | 0 / 0 | 0 / 0 | なし |
| keypoints | 125 | 125 | なし。rows、cols、全 blob hash が一致 |
| descriptors | 125 | 125 | なし。type、shape、全 blob hash が一致 |
| raw matches | 7,750 | 7,750 | なし。全 pair、rows/cols/blob hash が一致 |
| two_view_geometries | 7,750 | 7,750 | なし。全 pair、inlier rows/blob、config、F/E/H/qvec/tvec blob hash が一致 |

keypoint の binary/numeric difference は 0、descriptor の binary difference は 0、raw match の changed/only-one-side pair は 0 である。two-view geometry も changed edge 0、only-one-side edge 0、inlier-count difference 0、config difference 0 である。

追加 table と `qvec` / `tvec` を含む read-only 再比較は、ignored `results/colmap/main-front/nondeterminism-v1/database-semantic-comparison-v2.json` に保存した。

したがって、最終 DB で観測できる最初の semantic difference は**存在しない**。mapper-relevant DB state（cameras、images/ID order、keypoint coordinates、verified correspondence、configuration）は同等である。descriptor/raw match も含め、比較した upstream-only state も同等だった。

ただし、両 DB は mapper 完了後に取得したものである。SQLite file-level layout または mapper 実行前の transient handoff state については、この最終 DB 比較だけから同一だったとは証明できない。

## Frozen DB mapper replay

#63 Run 1 の final database を source として二つの replay copy を作成し、feature extraction、matching、geometry verification を行わず mapper だけを実行した。二 replay DB の mapper 完了後 hash はともに `e66275ed430226af8c0152a07cf3b82b64af25a10dd6d2b7a3e828e1ddfedbe8` で一致する。実行時 runner には source と copy の pre-mapping hash が一致しなければ fail closed する検査があるが、既存 `comparison.json` は post-mapping hash だけを保存している。このため保存 artifact 単体から source と pre-mapping copy の byte identity を独立再検証することはできない。runner は以後 pre/post hash を分けて記録するよう修正した。

| replay | unique registered | models | largest | mapper runtime |
| --- | ---: | --- | ---: | ---: |
| 1 | 115 | 40 / 48 / 67 | 67 | 33.514373 s |
| 2 | 115 | 40 / 48 / 67 | 67 | 32.545958 s |

二つの replay は exact model membership、overlap set、frame38 / frame39 / frame40 membership、v4 supplementary membership まで一致し、いずれも #63 Run 1 の 40 / 48 / 67 structure と一致した。frame38 / frame39 / frame40 は二つの前方モデル双方に含まれる。19.9 / 21.1 / 21.3 / 21.9 s supplementary は双方、23.9 s は later 側のみである。frontier overlap 20 枚と canonical frame47--66 の 20 枚 overlap も一致した。

mapper logs の initial pair sequence も一致した。順に #25/#26、#57/#56、#81/#92、#116/#115、その後の小モデル探索で #118/#117 である。

## Diagnosis

**Outcome D**: 実行済み artifact から、意味のある差を単一 stage に局所化できなかった。

最終 DB の mapper-relevant state は完全に同一で、二 replay の post-mapping DB hash と structure は一致した。この測定は、Run 1 final DB を入力にした mapper-only replay が少なくとも二回は同じ structure に到達したことを示す。ただし source/pre-mapping copy の byte identity は保存 artifact から独立再検証できないため、この結果を byte-identical frozen input の永続的証拠としては扱わない。#63 Run 2 の 16 / 116 分岐が発生した実行直前の database byte state や process-level handoff も保存されていないため、「upstream nondeterminism」とも「mapper nondeterminism」とも断定しない。

## 116-image model の解釈

#63 Run 2 の 116-image model は、v4 image set が大きな coherent reconstruction を生み出し得るという観測である。しかし再現しておらず、correct geometry や新たな controlled reference を証明しない。dense reconstruction、model merger、baseline promotion の根拠には使わない。

## 次 Issue への推奨

次に行うべき方向は一つだけである。**fresh v4 pipeline の feature/matching 完了直後、mapper 開始直前に database file hash、SQLite checkpoint state、semantic snapshot を保存し、その frozen pre-mapper DB を replay する handoff-capture experiment** を設計する。この Issue では実行しない。

## Validation

raw video、prepared data、canonical selection、v1/v2/v3/v4 manifests、#41、#53、#55、#57、#59、#61、#63 artifacts を変更していない。raw video と v1--v4 manifest の SHA-256 を確認した。新たな DB copies、sparse outputs、logs は ignored `results/colmap/main-front/nondeterminism-v1/` に隔離している。

#63 Run 1 source DB に SQLite `-wal` / `-shm` sidecar は存在しなかった。以後の replay runner は sidecar state が存在すれば fail closed する。
