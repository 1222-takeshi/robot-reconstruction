# M10-04 adjudication review

Issue #133 の再開条件 A–G を既存 evidence から監査した。
Provenance record: `docs/m10-04-deviation-adjudication-v1.json`、commit `36c42a2`。
既存 evidence と凍結 protocol は保持し、B 推論、profiling 再実行、A 再実行は行っていない。

## Independent review

Read-only reviewer: `/root/da3_deviation_adjudication`。

質問: Could the prohibited second 64-frame profiling execution have influenced
tier selection, candidate generation, evaluator configuration, gate thresholds,
or interpretation?

回答: first 64 は独立に上限超過を示すが、実際の tier announcement が second 64 の
11,907 MiB を引用している。Gate G の「second 64 に基づく科学判断なし」は
既存証拠から確立できない。BLOCKING = 1。B 実行とマージは停止する。

First failure: `2026-10-04T22:48:18.488176789+09:00`、11,927 MiB。
Second dispatch: `2026-10-04T13:48:56.638Z`。
Tier announcement: `2026-10-04T13:49:17.733Z`、second の11,907 MiBを根拠に32を表明。
Frozen safety threshold は実装上 `11.5 * 1024 = 11,776 MiB`。
Reviewer の初回回答にあった11,796.48 MiBは計算誤記であり、判定には影響しない。

Reviewer は IMPORTANT = 1 として canonical A 実行コードの履歴明示を要求した。
Canonical evidence は `A-primary-1/` と `A-rerun-1/`。
先行 `A-primary/` は inference 後、存在しない optional `sky_mask` 属性の直接アクセスで
export に失敗した。`2026-10-04T13:49:33.846Z` に official exporter と同じ
`getattr(prediction, "sky_mask", None)` に変更した後、canonical A を実行した。
この変更は optional attribute の absent case を処理するもので、checkpoint、preprocessing、
confidence threshold、pixel unprojection、pose conversion は変更していない。
Native depth/confidence/poses/intrinsics と dense/poses artifact は canonical A 二回で
byte-identical。したがってこの履歴明示の指摘を記録で対応した。

## Roadmap への返却

Gate G 未成立のためユーザー指定の STOP 条件を適用する。
Protocol deviation は `major_procedural` として保持する。
「endpoint influence がない」とは確定しない。Scientific Outcome は未判定。
Project Result は Partial を推奨。#133 を Success として close/merge しない。
次の判断は Roadmap に返し、新 Issue の作成・実装は自動で行わない。

## Validation

- JSON syntax / threshold / exclusion flag: PASS。
- A native/geometry/pose の6 artifact SHA-256 比較: byte-identical。
- Frozen protocol SHA-256: precommit と一致。
- evaluator / frozen baseline / inputs の git diff: unchanged。
- `git diff --check`: PASS。
- pytest / ruff / common evaluation / blind review: 未実施。

## 目的

実験の再開条件を contemporaneous evidence で検証し、科学結果の判断と実行手続きの
integrity を混同せず、証明できない非影響性を bake-off の結論として扱わないため。
