# M10-07 — operational preflight history / canonical execution

## 目的

古典的RGB-only SfM/MVSを同じ凍結M10 baselineで比較する。今回のinfra failureを
COLMAP geometry結果と混同せず、停止規則と歴史的証拠を保持する。

## 最終科学判定

Issue #138 / PR #139、Parent #126はOPEN維持。Issue/PRの現在の状態はGitHubが正本。
Scientific Outcome A：A/Bともpoint-only laneのGate1–4 PASS、Gate5 N/A（meshなし）。
全Gate総合winner、Fusion適合、寸法精度は主張しない。
詳細・raw結果・匿名verdict・reviewは[m10-07-results](m10-07-results/README.md)。
Roadmapによりattempt-0はNON-SCIENTIFICのimplementation/operational failureと裁定され、
Outcome Dではない。元停止記録とfail evidenceは不変で保存する。

## 初回失敗

2026-10-05T03:51:59Z、synthetic `database_creator` がexit1。
Adapterが相対`database_path`を渡し、subprocess cwdからworkspace prefixが
重複解釈されたため、親directory不在でoption validationが失敗した。
COLMAP stock executable/source/environment破損ではない。
GPU SIFT/matching/mapper/PatchMatch、実Capture reconstruction処理は未実行。
事前reconnaissanceではRGB dimensions/EXIF metadataのみ読み取っている。

元のlog・stage JSON・provenance・failureをそのまま保持し、hashを
[preflight-stop.json](m10-07-preflight-stop.json)に記録した。
初回help stdout hashが空だったmetadata gapも開示。Binary/source identityは実検証済み。
初回停止後はRoadmap承認まで再実行していない。

## 修正・検証（初回停止時点の履歴）

Path operandsとCLI outをabsoluteへresolveするinfra-only修正を実装。
Helpがstderrに出るため、今後のprovenanceはtimestamped log headerを除いた
combined help outputをhash化する。初回recordを置き換えていない。
科学設定、frozen protocol/hash、camera/matcher/tier rule、evaluator/ROI/baseline不変。

実行済み: focused pytest 24 passed、scoped ruff check/format check、diff check PASS。
M10 suiteはpath修正時107 passed/5 skipped、最新metadata修正後の結果はPRコメント参照。
未実行: root全pytest、GPU smoke再試行、実Capture preflight/canonical/evaluator/blind review。
Historical untracked MapAnything mask annotation failureは本PRのregressionではない。

実行前3独立レビューはBLOCKING0/IMPORTANT0。Path-only fixの独立再レビューも0/0。
実験結果・最終Quality Gateのレビューは、canonical未実行なので未完了。

## Roadmap承認とattempt-1

Roadmapが修正後のoperational attemptを1回だけ明示承認した。
[authorization](m10-07-attempt-1-authorization.json)を実行前にcommitし、
`results/m10/colmap-m10-07/attempt-1/preflight`へ完全分離した。
元のpreflight-stop.json（古いOutcome D表記を含む）と元証拠は変更していない。
訂正はauthorization内の新しい裁定として記録した。

attempt-1 synthetic smoke PASS。実Capture64-viewのfeature/matchingは
A/BともSUCCESS。凍結の保存receipt消費規則によりlarge/64をproduction tierに採用。
Profiling geometryは未閲覧。Synthetic mapperの既知no-model exit1は、
最初から定義したstartup-only例外でありcanonicalの例外ではない。
[result](m10-07-attempt-1-result.json)にtimestamps/resources/hashesを保存。

A canonical primaryを新規開始。以後のresource/canonical/evaluationに対する
ERROR/STOP/no-retry規則は一切緩和していない。Gate/blind/Outcomeはまだ未判定。
DB/画像/native model/dense/point cloud/renderはGit管理外。

## 継続完了の証拠

上記attempt-1時点の後、A-primary/rerun、B-primary/rerunの新規4実行を完了。
各captureのposes/sparse/dense PLYはbyte-identical、評価metrics/placement/render hashesも同一。
再構築/プロファイル/evaluatorは今回のレビュー再開後に再実行していない。
保存された12匿名sheetを独立fresh read-only CLI reviewerへ渡した。
方法identity/過去Outcome/project docsを渡さず、verdictをc868ecaでcommitした後にmapping開示。
COLMAP A03/B01はblind Gate2/4 PASS。最終Outcomeは上記最終科学判定を参照。
最新M10 tests109 passed/5 skipped、ruff/format/diff PASS。既知のroot pytest失敗は別記録。
