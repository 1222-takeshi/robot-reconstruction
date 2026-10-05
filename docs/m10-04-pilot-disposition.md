# M10-04 pilot final disposition

## Outcome

Scientific Outcome: 未判定（UNDETERMINED）。Project Result: Partial。
Issue #133 は major procedural deviation を含む exploratory/pilot 実行として終了する。
DA3 の M10 geometry 成否は判定していない。

## Protocol deviation

最初の64-frame profiling は11,927 MiBで上限11,776 MiBを超過した。
その後、禁止された二度目の64-frame profiling（11,907 MiB）を実行した。
両方の証拠を原位置で保持し、二度目を科学判断の根拠として採用しない。
Protocol commit: `b221f4817a21d03094cf5150339d0c1f8e15a9a2`。
SHA-256: `261235b6cfeeb7723a804fc2da1c6305f5ce3a566f97eeb9df2e1d66eb22c083`。

## Why Gate G failed

First 64 だけで凍結規則上32が選ばれるが、当時の採用表明はsecond 64の
11,907 MiBを引用した。Contemporaneous evidence からsecond実行の判断への
非影響性を立証できず、独立reviewerがBLOCKINGと判定した。

## Why the gate was not relaxed

BLOCKING 後の acceptance criteria 変更は遡及的緩和になるため、Roadmap は不承認とした。
Gate G を維持し、#133 はcompleted bake-offとして扱わない。

## Preserved evidence

- `docs/m10-04-deviation-adjudication-v1.json`: exact chronology、hash、adjudication。
- `docs/m10-04-adjudication-review.md`: reviewer BLOCKING、A export failure履歴。
- `results/m10/da3-base/profile-large-failure/failure.json`: first failure。
- `results/m10/da3-base/profile-large-preserved/failure.json`: excluded deviation。
- `results/m10/da3-base/A-primary/failure.json`: optional sky_mask属性アクセスによるexport失敗。
- 成功16/32の計測と当時のtier表明は既存timestamped session logに保持されている。

全 profiling はPILOT / NON-CANONICAL hardware evidence。
16/32/64の再profiling、追加A推論、B推論、common evaluation、blind reviewは行わない。
Heavy artifactはGit ignored。凍結evaluator、baseline、ROIは変更していない。

## Non-canonical A evidence

`A-primary-1/` と `A-rerun-1/` は32-frame PILOT / NON-CANONICAL出力。
Depth、confidence、W2C extrinsics、intrinsics、dense PLY、poses JSONLの6 artifactは
byte-identical（exact hashはadjudication JSON）。旧記録のcanonicalという語は当時の
trial内ラベルであり、最終Roadmap判断で全#133出力をnon-canonicalとする。
M10 candidate、Gate、blind review、final DA3 quality evidenceには使用しない。

## Validation / merge disposition

JSON syntax、artifact hash比較、protocol identity、evaluator/baseline差分なし、
`git diff --check`を確認。pytest/ruff/geometry validationは未実施。
正常なcode Quality Gateは未完了のため#133 branchは未マージで保持する。
未完成adapterは実装履歴としてbranchに保存し、採用済み実装とはしない。
#133 Status=Done、Result=PartialはProject権限不足のため手動更新を依頼する。
#126 はOPENを維持する。

## Recommended next step

新しいclean confirmatory DA3 Issueで32 viewsをcanonical inference前にprecommitする。

## 目的

Protocol deviationを含むpilotとcanonical DA3 bake-offを分離し、失敗した実行手続きの
履歴を保持しながら、科学的integrityを守るため。
