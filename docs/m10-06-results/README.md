# M10-06 MapAnything Apache — Outcome C

## 目的

RGB-only MapAnything Apacheが、凍結M10 metric baselineより有用なrobot geometryを
生成できるかを、metric-scale claimも含め事後調整なしで判定する。

## 結論

#136の科学的Outcomeは **C**。A/Bとも数値・匿名レビューのGate 2がFAIL。
Gate 4は **INCONCLUSIVE** であり、FAILまたはPASSに読み替えない。
実験完了のProject ResultはSuccessであり、モデル候補の成功を意味しない。
#126は継続。VGGT/DA3/MapAnythingの自動tuningは行わない。

## 凍結と実行環境

WSL2 / Ubuntu 24.04 / RTX 4070 SUPER 12GB。
Protocol precommit: `bd03943318c16f0270e9bd68af43110842daf550`。
Protocol SHA-256: `dab1113d26305d55228c8ff198f32209377f939fd4a0a3f9cab3fde6bd537d0a`。
Profiling・全canonical実行のadapter SHA-256は
`9aef36aa6bbcc0618894b6e5fef71b129585394c208e7d7057ccd60f9b8ea649`で同一。
上流、checkpoint、DINOv2の完全なpin、実バイト検証、fresh環境のlockは
[provenance](../m10-06-provenance.md)を参照。

公式preprocessingは1920×1440 → Lanczos522×392 → center crop518×392、
tensor HW392×518、DINOv2 normalization。RGB-only whitelistを全入力に適用し、
ARKit/LiDAR priorsを拒否した。Memory-efficient=True、minibatch1、AMP bf16、
seed0、eval/inference_mode、cudnn.benchmark=False、TF32状態固定。
返却native tensorはfloat32、maskはbool（公式head内のautocast無効化）。

## Quality-blind profiling

| 順序 | Frames | Capture | Status | Reserved GiB | Total GPU MiB |
| --- | ---: | --- | --- | ---: | ---: |
| 1 | 16 | A | SUCCESS | 6.3046875 | 7888 |
| 2 | 16 | B | SUCCESS | 6.3046875 | 7888 |
| 3 | 32 | A | SUCCESS | 7.814453125 | 9434 |
| 4 | 32 | B | SUCCESS | 7.814453125 | 9434 |
| 5 | 64 | A | SAFETY_LIMIT | 11.0078125 | 11896 |
| — | 64 | B | NOT_RUN | — | — |

最初の64Aで10GiB reserved / 11776MiB totalの固定上限を超え停止。
再試行・64B・上位tier実行なし。両Captureで安全完了した最大tierをledgerから
機械的に選択し、**medium / 32 views**をproduction前に記録した。
Profilingはresource/status/provenanceのみ保存し、geometry/render/qualityを
生成・保存・閲覧せずnative dense tensorsを破棄した。

## Canonical A/Bと再現性

新規実行はA primary → A rerun → B primary → B rerunの4回のみ。
Profiling出力や旧M5出力はcanonical candidateに流用していない。
各Captureで15 native fields×32 views＋geometry/posesの482 artifactsがbyte-identical。
10 deterministic renders、metrics、placement、Gate decisionsも各primary/rerunで一致。
Role/timingを含むrun metadataまでbyte-identicalとは主張しない。

| Run | Total s | Inference s | Points |
| --- | ---: | ---: | ---: |
| A primary | 19.1093 | 6.1785 | 4737659 |
| A rerun | 20.1409 | run metadata参照 | 4737659 |
| B primary | 20.8000 | run metadata参照 | 4659855 |
| B rerun | 20.2618 | 6.1420 | 4659855 |

Totalはpreprocessing/model load/inference/exportを含み、先行hash検証のCLI全時間ではない。
全production peak allocated7.390646GiB / reserved7.814453GiB / total8836MiB。
CPU peak RSSは約10311–10312MiB（約10.07GiB、run metadataのkeyはmb表記）。

## Scale・共通評価・Gate

`METRIC_NATIVE / CANDIDATE_LOCAL`。モデル予測metric scaleはnative points/depth/
camera translationsへ既に適用済み。Adapterで二重適用せず、factorは診断として保存。
sensor-native scale、寸法精度、metrology保証ではない。
Native poseはOpenCV c2w、M10保存は`c2w @ diag(1,-1,-1,1)`のみ。
World pointsをflip/rebase/scale-fitしない。
公式combined mask AND finite pointsを採用し、edge rejectionはdepth AND normal。
confidence percentile、ROI prefilter、method-specific cleanupはない。

Unchanged evaluator・baseline・ROIでrigid Kabsch placementのみを実施。
Scale-free fitはGate 2診断でありcandidate scaleの補正には使わない。

| 指標 | Capture A | Capture B |
| --- | ---: | ---: |
| Pose RMS m | 2.122387 | 2.097161 |
| Scale-free fitted scale | 0.134931218 | 0.131977798 |
| Scale 1からの乖離 | 86.5069% | 86.8022% |
| Gate 1 | PASS | PASS |
| Gate 2 | FAIL | FAIL |
| Gate 3 | NUMERIC_CRITERION_MET | NUMERIC_CRITERION_MET |
| Gate 4 | INCONCLUSIVE | INCONCLUSIVE |
| Gate 5 | N/A（meshなし） | N/A（meshなし） |

Gate 2の0.05m RMS / 5% metric-scale条件は変更なし。
Gate 3の数値criterion達成はcoherent robot coverageの主張に昇格させない。
**B L0はstray/ambiguous LiDAR pointsによりcoverageを過大評価する可能性があり、
歴史的blind Gate 4 FAILも保持する。baseline/thresholdは変更していない。**

## Blind review

MapAnything/full L0/full L1の固定10viewsを全て匿名contact sheetsに収録。
Sheet/mapping hashをreview前にcommitし、reviewerは12 PNGのみ閲覧。
Verdict固定後にmappingを開示した。A02/B03（MapAnything）は拡散したpointsで
chassis/wheel/underside continuityが確認できずGate 2 FAIL。
重複/smearを評価できるgeometryが成立しておらずGate 4はINCONCLUSIVE。
詳細は[blind-review.json](blind-review.json)。

## Error preservation・artifact safety・license

最初のsummarizeでfull baseline引数不足によるCLI errorを保存。
全8 pinned L0 baseline resultを指定する正式summarizeで解消した。
追加推論・parameter変更・evaluator変更はない。
Checkpoint/RGB/native arrays/point clouds/rendersはGit管理外。Trackedはcode/
config/environment/provenance/compact evidence/hashes/docsのみ。
Code/model/DINOv2はApache-2.0だが、GPLv3 plyfile、MPL-2.0 certifi、NVIDIA wheels
とtransitivesの配布license確認は別途必要。製品利用安全とは結論しない。

## 限界と次の一手

32-view単一frozen laneの結果であり、モデル全般の能力や物理寸法精度の検証ではない。
Metric scaleが外れたまま固定ROIへ配置した評価であり、scale修正後の見た目を評価しない。
次の推奨は **古典的SfM/MVS familyの比較** の1つのみ。自動実装・tuningは開始しない。

## PR size

Protocol、fail-closed adapter/tests、environment lock、compact evidenceを1 scientific unit
として1 PRに保持する。通常small-PR目安を超えるが、分割するとprecommitと実行証拠の
対応が読みにくくなる。共通evaluatorの変更や無関係なrefactorは含まない。
