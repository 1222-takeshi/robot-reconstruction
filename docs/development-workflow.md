# 開発ワークフロー

この文書を、Issue駆動開発、PR、検証、レビュー、マージに関する正規仕様とする。
各指示書・テンプレートは、この文書と矛盾してはならない。
## 1. Issue駆動開発

1. 作業開始前に `PROJECT_CONTEXT.md` と `TASKS.md` を読む。
2. アクティブな Issue/task を1件だけ特定する。
3. その Issue に直接関係するファイルだけを調査する。
4. 変更前に短い計画を示し、実装からQuality GateまでIssueの範囲で完了させる。

将来のマイルストーンや別のIssueを先行実装しない。必要な将来作業は実装せず
GitHub Project の Parent Issue / Sub-Issue に記録する。Issueが大きすぎる場合は、
実装前に分割する。

### 1.1 GitHub Projects の計画レイヤー

GitHub Project **Robot Reconstruction Development** を、人間向けの計画と
進捗の正本とする。`TASKS.md` は AI エージェントがリポジトリ内で参照する
簡潔な roadmap snapshot であり、Project の item や field を重複管理しない。

作業開始前に、次を順に行う。

1. 対象の Phase / Parent Issue（M1--M8）を特定する。
2. 対応する open Sub-Issue を選択する。存在しないリポジトリ変更には新規
   Sub-Issue を作成し、closed Issue を再利用しない。
3. Sub-Issue を対象 Parent Issue に親子リンクし、Project に追加する。
4. `Phase`、`Work type`、`Status` を設定する。
5. 通常の Issue → branch → PR フローを実行する。

親子リンク後は Parent Issue の Sub-Issue 一覧と Project item の両方を確認する。

状態は、実装開始時に `In Progress`、PR 作成時に `Review`、squash merge と
Issue close 後に `Done` とする。実験は完了後に `Result`
（`Success` / `Partial` / `Failed` / `N/A`）を記録する。

既存の Project metadata は、対象 Issue の作業状態に必要な範囲だけ更新する。
他者が管理する field 値や view 設定を無関係に上書きしてはならない。
## 2. 小さく焦点を絞ったPR

- 1つのPRは、1つの一貫した関心事だけを扱う。
- 大きなPR 1件より、複数の小さなPRを優先する。
- 無関係なfeature、refactoring、documentation cleanup、tooling、formattingを
  混在させない。
- アクティブなIssueの外側で、ついでの整理やクリーンアップを行わない。
- 強く結合した変更を、理解や検証が難しくなる形で人為的に分割しない。
- 目安として、実用上可能な場合は変更行数を約300行以下にする。
- 変更行数が約500行以上になった場合は、分割すべきかを明示的に評価する。
- 生成ファイル、lockfile、避けられない機械生成変更は、この目安から除外する。
PRを開く前に、次の3点を明示的に確認する。

1. これは最小の一貫した変更か。
2. 別のIssue / PRへ移せる部分はないか。
3. 除外すべき無関係な変更は残っていないか。

## 3. 標準フロー

```text
Issue確認
  → 実装
  → 最小限の検証
  → PR作成
  → 複数視点レビュー
  → 必要な修正
  → 再検証
  → 最終Quality Gate
  → 条件を満たす場合のみマージ
```

CIはこのワークフローPRの対象外とする。CIが必要になった場合は、別の
フォローアップ Issueとして扱い、このIssueの実装に含めない。
## 4. テストとValidation

変更後は、変更内容に対する最小限の関連検証を実行する。必要に応じて次を含める。

- unit/integration test
- 文書・テンプレートの構文または存在確認
- 再現手順の確認
- 対象機能に固有の診断コマンド

報告では、正確なコマンド、成功した検証、未実行の検証を分けて記載する。
実施していないハードウェア検証、再構成結果、実験結果を主張しない。

## 5. 静的解析

コード変更時は、変更に関連するformatter、linter、type checkerなどを実行する。
文書のみの場合は、適用可能な構文・リンク・テンプレート検証を実行し、コード
静的解析がない場合は「未適用」と明記する。大規模な依存関係・システム変更は
必要性を説明してから行う。
## 6. 複数視点レビュー

PR作成後、少なくとも次の視点で自己レビューまたはレビューを行う。

- **正確性**: Issueの受け入れ条件を満たし、誤った前提や矛盾がないか。
- **スコープ**: 1つのIssueに閉じ、無関係な変更や将来作業を含まないか。
- **再現性**: 手順、パラメータ、検証結果が再現可能か。
- **安全性・資源**: 破壊的操作、raw入力の上書き、不要な依存関係、GPU資源の
  過剰使用がないか。
- **文書・運用**: 必要な説明、テンプレート、報告、制約が整合しているか。

指摘があれば修正し、関連する検証を再実行する。
## 7. Quality Gateと制御されたマージ

次のすべてを満たすまでマージしない。

- Issueの受け入れ条件を満たしている。
- 変更範囲が最小の一貫したPRになっている。
- 必要なテストとValidationが成功している。
- 必要な静的解析が成功している、または未適用の理由が明記されている。
- 複数視点レビューが完了し、指摘への対応または判断が記録されている。
- PRサイズ確認がPASSで、分割すべき変更が残っていない。
- 未解決のブロッカーや、未説明の失敗がない。

分割可能な変更が残る場合は、先にフォローアップIssue / PRへ切り出す。マージ時
には、Quality GateとPRサイズ確認の結果を日本語で報告する。
## 8. 日本語報告

ユーザー向けの作業計画、Issue要約、変更予定ファイル、実装結果、テスト結果、
静的解析結果、Validation結果、複数視点レビュー結果、Quality Gate結果、PR作成・
マージ結果、エラーやブロッカーの説明はすべて日本語で記載する。source code、
identifier、command、command output、branch名、commit message、GitHub Issue/PR
title、一般的なtechnical termは、英語のままでもよい。

### Final Report

After completing and merging an Issue, the agent must provide a concise
Japanese final report containing:

- Issue
- Pull Request
- Merge commit
- Changes
- Validation
- Review / Quality Gate results
- PR size
- Purpose

#### Purpose

The final `目的` section must explain, in Japanese:

- なぜこのIssueを実施したのか
- 何の問題を解決するための変更だったのか
- この変更によって次工程で何が可能になったのか

Do not simply repeat the list of changed files.

Example:

目的:
- 元データと派生データを分離し、入力を破壊せずに再構成実験を行えるようにするため
- 複数の再構成手法を同一条件で比較できる基盤を作るため
- 次工程の画像前処理と再構成実験を再現可能に進められるようにするため

Important workflow correction:

A previously completed or closed Issue MUST NOT be reused for new repository changes.

Before modifying repository files:

1. Check whether the candidate Issue is OPEN.
2. Check whether it already has a merged Pull Request that completed its scope.
3. If the Issue is CLOSED or its original scope is already completed, create a NEW Issue.
4. Every new repository-changing concern requires its own new Issue, even if it modifies the same workflow/documentation as an earlier Issue.

Do not reopen or reuse an old Issue merely because the new change is related.

Report the newly created Issue number before implementation.
