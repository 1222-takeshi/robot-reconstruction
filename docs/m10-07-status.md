# M10-07 — operational preflight STOP

## 目的

古典的RGB-only SfM/MVSを同じ凍結M10 baselineで比較する。今回のinfra failureを
COLMAP geometry結果と混同せず、停止規則と歴史的証拠を保持する。

## 現在

Issue #138 OPEN、PR #139 Draft、Parent #126 OPEN。未merge、未完了。
Scientific Outcomeは未評価。今回attemptはOutcome D相当のinfrastructure stop。
COLMAP model qualityの成功・失敗を判定していない。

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
エラー後にpreflightを再実行したりtierを選び直したりしていない。

## 修正・検証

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

## 再開条件

Frozen resource protocolのERROR/STOP/no-retry規則を維持して停止中。
修正の存在を再試行の許可とは解釈しない。
再開にはRoadmapがこの初回failureを保存した上で、新しいoperational attemptの
許可・provenance分離方法を明示する必要がある。自動でprotocolを緩和しない。
Production tier未選定、A/B primary/rerunなし、Gate/blind resultなし。
DB/画像/native model/dense/point cloud/renderはGit管理外。
