# M10-04 execution stop

Issue: #133. Protocol precommit: `b221f4817a21d03094cf5150339d0c1f8e15a9a2`.
Protocol SHA-256: `261235b6cfeeb7723a804fc2da1c6305f5ce3a566f97eeb9df2e1d66eb22c083`.

## 停止理由

再開時の監査で、最初の64-frame profiling は既に安全上限を超えて終了し、
failure.json に evidence を保存していたことを確認した。
標準出力が回収されなかったことを evidence の欠損と誤認し、保存済み failure を
確認せず64を再実行した。これは事前固定した停止規則に反する。
追加推論、評価、Outcome A/B/C の確定、Quality Gate 通過、マージを停止する。
科学的候補の成否は未判定。実行手続き上の blocker として扱う。

## 保存済み evidence

Git ignored の `results/m10/da3-base/` に次を保持する。

- `profile-large-failure/failure.json`: 64 frames、allocated 5.0171046257 GiB、
  reserved 6.904296875 GiB、total GPU 11,927 MiB、wall 36.069200104 s。
- `profile-large-preserved/failure.json`: 不適切な再実行。64 frames、allocated
  5.0171046257 GiB、reserved 6.904296875 GiB、total GPU 11,907 MiB、wall 8.670339086 s。
- `profile-small-failure/failure.json`: adapter の strict load による初期失敗。
- `A-primary/failure.json`: optional sky_mask 属性への直接アクセスによる export 失敗。
- `A-primary-1/`、`A-rerun-1/`: 32-frame 完了 artifact。

A の depth、confidence、W2C extrinsics、intrinsics、dense PLY、poses JSONL は
primary と rerun で SHA-256 が一致する。これは Gate 判定や実験全体の有効性を
確立しない。Capture B、common evaluator、blind review は未実行。

16/32 の成功時計測は会話 tool output にあるが compact profile JSON の保存前だった。
保存済み evidence は削除・上書きしない。checkpoint、画像、geometry はコミットしない。

## 再開に必要な判断

停止規則違反を含む現実行をどう扱うかについて Roadmap 判断が必要。
凍結 protocol の事後書き換えや、既存 evidence を有効な完了実験とみなすことは行わない。
この記録は修正済み科学 protocol、完成した adapter、検証済み PR を意味しない。
