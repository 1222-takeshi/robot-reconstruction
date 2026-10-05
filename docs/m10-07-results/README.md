# M10-07 RGB-only COLMAP SfM/MVS

## 目的

同じ凍結M10 baselineで古典的SfM/MVSを比較し、learned familyの失敗を
RGB-only全体の限界と早急に同一視しないための実験。旧M3の継続ではない。

## Scientific result / Project position

Issue #138 / PR #139、Parent #126 OPEN。Scientific Outcomeは **A**。
A/BのGate1–4はPASS。Gate5は既存契約どおりN/A（meshなし）、PASSとはしない。
すべてのGateを通過した総合winner、Fusion品質、寸法精度を主張しない。
事前のprimary fused PLY/no_mesh=true、point-only Gate5 N/A可という契約から、
必要なpoint-geometry gatesを満たしたlane-specific Outcome Aと独立2視点が判断した。
これはGate5免除への後付け変更ではなく、secondary ranking資格も主張しない。
Project Resultは最終Quality Gate後にSuccess（実験完了）とする。

## Protocol / environment

凍結commit `fe4be23260bfdb3b1f65a80b52e84529660a38f4`、config SHA-256
`e59ca70f116343fc8339724ee877e01e6d8e5396ce8e2613bb2f2e8fd1c3f58b`。
WSL2 Ubuntu24.04 / RTX4070SUPER12GB、stock COLMAP4.0.1を変更せず使用。
Source `17cb850372452b8a662ab26173c390ee612a970d`、binary SHA-256
`28ae03c391f83a1043c830f05cbff7c9421f43d90621be502b5e389cca1975dd`。
Install/upgradeなし。Python adapter/evaluatorは既存`.venv-m10`。

RGB-only、shared SIMPLE_RADIAL、unknown focal2304・center960/720・radial0から開始。
全入力1920×1440、SIFT max8192/peak0.00667/edge10/affine0/DSP0、resize/crop/maskなし。
Exhaustive2016 pairs、seed0/thread1/GPU0、その他pinned defaults。
Sensor priors、ARKit K/depth/pose入力、LiDAR fitting、A/B alignmentは行っていない。

## Operational preflight history

attempt-0はsynthetic database_creatorのrelative-path/cwd double-resolutionでFAILED。
非科学的operational failureで、修正前に実Capture再構築はない。元log/stage/provenance/
failure/[stop record](../m10-07-preflight-stop.json)をそのまま保持した。
元record内の古いOutcome D表記は別のRoadmap authorizationが訂正する。

attempt-1は承認された唯一のcorrected operational attempt。別root/provenanceでPASS。
path/help/receipt routing以外の科学設定変更なし。Synthetic startupと、実64A/Bの
SIFT/matching resource-only preflightを実施し、保存receiptからlarge/64を機械的に選定。
実画像preflightでmapper/geometry/evaluator/renderを実行・閲覧していない。

## Canonical A/B / sparse and dense

順序はA-primary → A-rerun → B-primary → B-rerun、新規DBからの4実行のみ。
resource outputsをcanonicalへ流用せず、結果後の第三実行なし。

| capture | input / registered | sparse points | mean point reprojection px | fused dense points | pose RMS m | sector coverage / large L0 | largest component |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | 64 / 64 | 11,392 | 0.746056 | 875,755 | 0.004228 | 0.828704 / 0.675926 | 0.999326 |
| B | 64 / 62 | 15,567 | 0.755410 | 811,335 | 0.011842 | 0.763889 / 0.703704 | 0.999657 |

両captureでmapper exit0、登録率90%以上、finite nondegenerate posesを満たしdenseへ進行。
image_undistorter → PatchMatch Stereo → geometric stereo_fusionは全実行正常完了。
Bの2枚はSfM未登録であり、frozen input tierは64のまま。撮影dropとは別。
各mapper logにglobal BA event27件。これはsolver iterations数ではない。
個別BA iterations/terminationはstock default log未出力のためunavailableとし、
全solver convergenceを推測しない。Raw logsとhashはnative evidenceに保存。

## Scale / evaluation

ARBITRARY_SCALE / CANDIDATE_LOCAL。w2c scalar-first qvec/tvecを逆変換し、
c2wのcamera axesのみ`diag(1,-1,-1,1)`へ変換。World point geometryは不変。
既存evaluatorのcamera-centre Umeyamaはdiagnostic placementのみ。
Fitted scales A0.092820095/B0.084858374はmetric精度やnative scaleではない。
Evaluator/baseline/ROI/thresholdsを変更せず、large/64のpinned L0とGate3比較。
Coverage ratios A1.226/B1.086、90%登録率と0.8coverage criterionを両方満たす。
[raw summarize](summarize.md)のREVIEW_REQUIREDを改変せず、[final gates](final-gates.json)に
reproとblind判定を統合する。Full L0/L1はvisual contextで、same-tier scoringの代用ではない。

## Blind visual review / reproducibility

既存12匿名sheet/60source renderのhashを確認。Reviewer capacity failureを受け、
親contextを継承しないfresh CLI read-only sessionを使用。Shell/web/project docs無効、
12画像と固定rubricだけを提供し、method mapping/過去Outcomeを渡していない。
[anonymous verdict](blind-verdict-anonymous.json)を`c868eca`でcommitした後にのみmapping開示。
COLMAP A03/B01はGate2/4 PASS。Wheel separationとchassis/見える下面の整合性が確認され、
major duplication/smearは認められない。ただし局所穴、下部輪郭欠損、隠れた下面は残る。
Baselineへの今回のcontextual verdictはM10-02の凍結結果を置換しない。

A/B各々でposes・sparse PLY・fused PLYはprimary/rerun byte-identical。
Evaluator metrics・placement・render hashesも一致し、Gate decisionsは同一。
全workspace/log/runtime/role metadataまでbyte-identicalとは主張しない。

## Runtime / resources

| run | wall s | sampled total GPU MiB | peak child CPU RSS MiB |
| --- | --- | --- | --- |
| A primary | 2147.796 | 3065 | 4244.883 |
| A rerun | 2134.480 | 3062 | 4243.375 |
| B primary | 2060.297 | 3063 | 4182.117 |
| B rerun | 2069.759 | 3063 | 4178.801 |

0.5s samplingによるtotal GPUであり、allocator allocated/reservedやGPU-only timeではない。
wallはpipeline staging/export込み、initial provenance/CLI startupは含まない。

## Interpretation / limitations / recommended next step

凍結されたこのlaneでは、以前のlearned RGB-only lanesのOutcome Cと異なり、
古典的SfM/MVSがgeometry Gate2/4を満たした。RGB-only全familyの失敗は支持されない。
ただし64 views/native1920×1440対learned32/downsampledのconfoundがあり、familyだけの
因果的優位とは断言しない。Scaleは任意、meshなし、寸法/Fusion適合は未検証。
B L0はstray/ambiguous LiDARによりcoverageを過大評価し得る既知caveatを維持する。

推奨次工程は1つのみ：別Issueの凍結protocolでARKit pose/depthを用いる
sensor-conditioned reconstruction strategyを比較する。ここでは実装・実行しない。

## Validation / reviews / artifact safety

最新M10 pytest109 passed/5 skipped（optional Open3D）、scoped ruff/format/diff PASS。
以前のroot pytest530 passed/8 skipped/1 known unrelated untracked MapAnything failureを
本PRのregressionにしない。最終独立3視点＋protocol-integrity reviewの初回結果は
意味論/公平性0/0、再現性BLOCKING1（最終証拠3ファイルが未commit）/IMPORTANT0。
bd0a4bcで3ファイルをcommit後、affected documentsを独立read-onlyで再レビューした
（意味論＋公平性、再現性/安全性、protocol integrityの3reviewer）。結果は全視点で
BLOCKING0/IMPORTANT0、MINORのみ（`review-final-rereview.json`）。科学的処理は再実行していない。
新規commitはconfig/code/tests/compact evidence/docs/hashのみ。
RGB/DB/sparse binaries/dense maps/PLY/meshes/rendersはGit外で保持する。
1つの科学的unit（protocol/adapter/tests/evidence）のため1PR、将来strategy変更は混在なし。
