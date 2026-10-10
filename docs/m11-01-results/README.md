# M11-01 metricize frozen COLMAP with the ARKit trajectory — Outcome A

## 目的

M10で最もgeometryの整合性が高かったCOLMAP reconstructionを、同一frameのARKit metric camera
trajectoryだけをanchorとしてmetric worldへ移し、高精細なclassical geometryとARKitの
metric情報を組み合わせるarchitectureが成立するかを、geometry fittingなしで検証する。

## 結論

#147の科学的Outcomeは **A**。A/Bの両captureで、事前に凍結した全基準を満たした。
FIT cameraの軌跡だけから推定した、captureごとに1つのSim(3)が、held-out cameraの軌跡を
ミリメートル級で再現した。変換後のgeometryは、ARKit depthと大きく矛盾せず、M10-07の評価と一致した。
凍結した次手の規則により、**M11-02**（metricize済みCOLMAPとARKit depth/TSDFの比較と、hybrid
geometry policyの凍結）を作成する。この結果は、寸法精度、最終mesh品質、fusion準備、A/B fusionを
まだ確立しない。変換後の候補は `METRIC_PRIOR_ASSISTED`（native metricではない）。

## 手順（凍結protocolどおり）

- Protocol precommit `8f260af`、SHA-256 `2131c9c4…2f96`。凍結前にOpusを含む独立レビューを2 round
  行った（IMPORTANT 2件は凍結前に修正し、再レビューで0/0）。内容は
  [review-prefreeze.json](review-prefreeze.json)。
- 入力: 不変のM10-07 canonical（A 64/64 frames、B 62/64 frames）。ARKitの凍結M9 pose。
  `frame_index == sample_index == COLMAP image stem`で対応させ、COLMAP入力のRGB hashがARKit capture
  manifestと一致することを確認した（[frame-correspondence.json](frame-correspondence.json)）。
- 分割: time順のregistered framesのうち、`position % 4 == 2` をHELD-OUT（A 16、B 15）、残りをFIT
  （A 48、B 47）とした。端のframeはheld-outにしない。ARKit centreだけからazimuth coverageを確認した
  （A 11 / B 10 / 12 sector）。
- 推定: 決定的なUmeyama（FIT centreのみ、scale > 0、det = +1）。RANSAC、outlier除去、ICP、sensor
  geometryは使っていない。変換の結果は[transform.json](transform.json)。
- held-out基準を通過した後にだけ、sparse/dense geometryとcameraへ、凍結したSim(3)をそのまま適用した。
- `decide`コマンド（凍結コード）が、基準だけからOutcomeを計算した（[decision.json](decision.json)）。

## Held-out検証（主たる証拠）

| 指標 | 基準 | A（16 cameras） | B（15 cameras） |
| --- | --- | ---: | ---: |
| Translation残差 median | ≤ 20 mm | 3.63 mm | 3.47 mm |
| p90 | ≤ 30 mm | 5.64 mm | 9.67 mm |
| max | ≤ 50 mm | 6.37 mm | 14.04 mm |
| Orientation残差 median / p90 | ≤ 2° / ≤ 5° | 0.44° / 0.52° | 0.67° / 1.02° |
| 軌跡形状（pairwise距離の相対誤差）median / p90 | ≤ 3% / ≤ 8% | 0.63% / 1.23% | 0.51% / 1.34% |
| 推定scale（COLMAP → m） | – | 0.092801 | 0.084816 |
| Fold間のscale変動 | ≤ 1.5% | 最大0.064% | 最大0.128% |
| Fold間のheld-out median / p90 | ≤ 20 mm / ≤ 40 mm | 3.6〜4.2 mm / 5.6〜6.5 mm | 3.5〜4.3 mm / 9.5〜11.1 mm |

Contiguous blockを丸ごとheld-outにした外挿のstress test（diagnostic、基準なし）でも、
medianは4〜11 mm、scaleは±0.5%以内だった。FIT cameraのRMS（A 4.25 mm）は参考値で、
主たる証拠ではない。

## 変換後geometryの検証（fitting証拠ではない）

- ARKit raw depthとの比較（held-out cameraのみ、frozen ROI内）: median |差| A 1.42 cm、B 1.23 cm。
  5 cm以内の割合はA 91.8%、B 89.3%。符号付きmedianはA −1.24 cm、B −1.01 cm
  （COLMAPの表面がARKit depthよりわずかに手前）。基準は「gross contradictionの検出」で、
  精度の主張ではない。
- 凍結evaluator（unchanged）での確認: 全camera（FIT + HELD-OUT）のpose RMS A 4.23 mm / B 11.87 mm、
  scale-free scale 1.0002 / 1.0005、largest component 0.9993 / 0.9997。M10-07の値と一致（ROI点数の比
  1.0000 / 1.0005、thickness p90の比0.995 / 1.008、sector coverageの差は最大0.005）。
- Placement stability: FIT-onlyの変換と、M10-07のall-cameraの変換との差は、ROI内の点でp99 A 0.09 mm、
  B 1.04 mm（基準は20 mm）。

## 再現性

A/Bとも、primaryとrerunの5つのartifact（poses、dense、sparse、metrics、candidate）がbyte-identical
（[reproducibility.json](reproducibility.json)）。

## 運用上の不具合（科学的結果には影響しない）

attempt 1では、実装の不具合で `placement_stability` の呼び出しが抜けていた（整形後に挿入が一致せず、
黙って失敗していた）。held-outの残差は決定的で、凍結した要素（split、estimator、閾値、基準、入力）は
変えていない。protocolの`operational_failure_policy`に従って修正し、端から端までのtestを追加して、
同じ凍結protocolでattempt 2を実行した。attempt 1とattempt 2で、変換・held-out・fold・block・depth検証が
byte一致していることを確認した（[attempt-1-defect.json](attempt-1-defect.json)）。
attempt 1の出力は消さずに保存している。

## 限界と解釈

- ARKit poseは検証済みのreferenceだが、ground truthではない。ARKit VIOとCOLMAP SfMは、同じ画像を
  入力に持つので、完全に独立した推定ではない。ここで確認できたのは、2つの軌跡推定が同じ形状を、
  FIT以外のcameraでミリメートル級で共有することであり、物理寸法の精度ではない。
- held-outはFITと交互に並ぶ（軌跡に沿った内挿）。外挿はblock diagnosticで確認し、基準にはしていない。
- 数値の一部は構造上通りやすい（evaluatorのscale-freeは、cameraの3/4がFITのため1に近くなる。
  azimuth coverageはsplit設計の確認にすぎない。placement stabilityは全camera fitがFITを含む）。
  独立した証拠としては数えない。
- ARKit depth、L0、L1は同じLiDAR sensor由来で、独立した証拠ではない。depthとの比較は、符号付きmedianが
  約−1 cmで、COLMAPがわずかに手前にある。原因（floater、LiDARの縁、z-bufferの最小値の偏り）は、
  本Issueでは分離していない。
- Bはregistered 62/64 frames（tierの350と351は未登録）。変換後のgeometryはfloat32 xyzのみ
  （colorとnormalは証拠artifactに含めていない）。
- 寸法精度、最終mesh品質、fusion準備、A/B fusionは確立していない。

## 次の一手（凍結した規則に従う）

**M11-02**: metricize済みCOLMAPとARKit depth / TSDFの相違を評価し、実際のfusionの前に、
信頼するgeometry source、disagreementの扱い、評価指標、fusionへ進む条件と拒否する条件を事前に凍結する。
policyが決まる前に、実際のgeometry fusionは行わない。

## Artifact safety

RGB、COLMAP DB/workspace、sparse/dense点群、変換後の点群、render、ARKit capture packageはGit管理外
（`results/m11/`）。Gitで管理するのはprotocol、コード、tests、frame対応のmanifest、変換、
compactな指標、hash、review記録、docsのみ。
