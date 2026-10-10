# M10-10 ARKit pose + intrinsics + raw sceneDepth MapAnything — Outcome B

## 目的

M10-09でposeとcalibrationを与えても残ったghost/smearについて、raw ARKit sceneDepthだけを
新しいsensor inputとして追加し、learned dense depth / point geometryの誤差が残存failureの
主要因かをpaired ablationとして検証する。

## 結論

#144の科学的Outcomeは **B**（部分的な改善）。raw depthで条件付けると、M10-09では不整合だった
geometryが、A/Bの両方で「一つのrobot body」として読めるようになった
（blind Gate2: FAIL → PASS、同じsession内でM10-09より全観点で上位、数値Gate2もPASS）。
一方でblind Gate4は両Captureでまだ**FAIL**だった（20/50 mmの断面で、ずれた壁が複数位置に現れる。
余分な面と孤立した線も残る）。必要なgateをすべて満たしてはいないのでAではない。
同じsessionでは、M10-10はL0/L1より下位だった。
凍結した次手の規則により、MapAnythingの条件付けablationは自動では追加しない。
Roadmapに戻り、architectureレベルで判断する。#126は継続する。

## Paired ablationの範囲

- 変更点: `depth_z`（absent → raw ARKit sceneDepthを処理後518×392のpixel gridへnearest samplingしたもの）、
  `ignore_depth_inputs` / `ignore_depth_scale_inputs`（True → False）。
- 不変: RGB frame・bytes・処理後tensor、ARKit poseとintrinsicsの入力、`is_metric_scale`、
  model/source/環境、推論設定、mask/edge/confidenceの出力policy、candidate構築、evaluator/baseline/ROI。
  機械生成の[paired-invariants.json](paired-invariants.json)と、64 framesについての
  [preflight.json](preflight.json)で確認した（processed RGBのhash、OpenCV pose、ARKit/processed
  intrinsicsはM10-09のrun logと保存入力に一致）。
- 使わない: smoothedSceneDepth、confidence（入力にも絞り込みにも使わない）、TSDF、累積LiDAR点群、
  hole filling、depth completion、各種filter、外部scale fit。
- ARKit depthは条件入力。評価するgeometryは、MapAnythingの予測出力のまま（深度点で置き換えていない）。

## Source-level semantics と depth/RGB alignment

詳細はprotocolの`source_audit`と[provenance](../m10-10-provenance.md)。

- `depth_z`は**(B,H,W)**で渡す。公式docstringの(B,H,W,1)は、実際にはRuntimeErrorになる。
- z-depth → 光線方向距離の変換は、pinnedの`infer`が、与えたintrinsicsから1回だけ行う。
  adapterはz-depthをそのまま渡し、事前変換しない。
- 非有限値は、1画素でもviewの正規化係数をNaNにする。そのため、非有限または0以下の値は0（無効）にする。
  凍結tierには無効値がなかったので、実データでは使われていない。
- 対応付け: 処理後pixel中心 → 公式K変換の座標 → 元RGB → ARKit depth座標（M9のpixel中心規約） →
  nearest（floor）。独立に導いた光線経由の座標と5e-14 depth pxで一致し、M9のbackprojectionに対する
  横ずれは最大0.0039×z（事前に導いた上限0.0040以内）だった。
- 公式K変換は、実際のPIL resamplingと最大約0.16 depth px異なる（518列中45列で隣のdepth画素を選ぶ。行方向でも、境界上の392行中4行で隣を選ぶが、差は3.5e-6 px）。
  モデルに渡すrayとは整合しているので、公式の変換をそのまま使った。

## Protocolと実行

- Precommit `9893247`、SHA-256 `19203c5a…97427b3c`。
- 凍結前に、Opusによる独立レビューを行った（BLOCKING 0 / IMPORTANT 3 / MINOR 4）。
  IMPORTANT 3件は凍結前に直し、再レビューで0/0を確認した。内容は[review-prefreeze.json](review-prefreeze.json)。
- Smokeは1回だけ（SUCCESS、reserved 7.94 GiB、total 9264 MiB）。canonical runは4回のみ。
  詳細は[execution.json](execution.json)。

## 結果（measured、M10-09 → M10-10）

| 指標 | A M10-09 | A M10-10 | B M10-09 | B M10-10 |
| --- | ---: | ---: | ---: | ---: |
| Pose RMS m | 0.067705 | 0.014030 | 0.073856 | 0.012624 |
| Rotation residual median deg | 2.9237 | 0.5581 | 2.3260 | 0.6410 |
| Scale-free fitted scale | 1.239166 | 0.960730 | 1.280335 | 0.963526 |
| Sector coverage | 1.0 | 0.87963 | 0.972222 | 0.865741 |
| Largest component | 0.995610 | 0.994907 | 0.998414 | 0.994640 |
| Isolated voxel fraction | 0.004879 | 0.002547 | 0.006364 | 0.001298 |
| ROI points | 1,208,403 | 1,768,472 | 953,291 | 2,077,682 |
| Learned metric_scaling_factor | 0.350610 | 0.581359 | 0.353073 | 0.533660 |
| 予測fx / ARKit fx（中央値） | 1.048 | 1.035 | 1.047 | 1.035 |
| 予測depth vs 入力depth（相対差の中央値 / p90） | – | 3.7% / 5.3% | – | 2.8% / 4.5% |
| Inference s | 6.199 | 6.287 | 6.274 | 6.254 |
| Peak reserved GiB / total MiB | 7.893 / 9571 | 7.941 / 9262 | 7.893 / 9571 | 7.941 / 9264 |

M10-09の値は、不変のM10-09 result/run logから読んだ（再実行していない）。
sector coverageはM10-10の方が低い（1.0 → 0.88、0.97 → 0.87）。ROI内の点は増えたが、
全方位を覆う割合は減った。Gate3の基準（L0の0.8倍）は満たしている。
入力depthのcoverage: 凍結tierのraw depth（256×192）に、非有限・0以下の値はない（有効100%）。
処理後gridへsamplingしたdepthの範囲は、Aが0.096〜3.23 m、Bが0.075〜2.97 m。

## Gate

| Gate | Capture A | Capture B |
| --- | --- | --- |
| 1 | PASS（674 artifacts byte-identical） | PASS（同） |
| 2 | PASS（数値: RMS 0.0140 m, scale 0.961 / blind PASS） | PASS（数値: RMS 0.0126 m, scale 0.964 / blind PASS） |
| 3 | 数値基準を満たす（※同じLiDAR sensor由来の基準） | 同 |
| 4 | **FAIL**（blind） | **FAIL**（blind） |
| 5 | N/A: no mesh | N/A: no mesh |

詳細は[final-gates.json](final-gates.json)。

## Blind paired review

- 各Captureで5候補（M10-10、M10-09、M10-08、L0、L1）を匿名化した。どの候補がdepth/calibration/poseを
  受けたか、ablationの存在は、reviewerに伝えていない。promptはM10-09と同一（hash `216a2127…`）。
- Sheet、nonce付きmapping hash、promptを`5df1dc3`でcommitし、verdictを`c9138fd`で凍結してから
  mappingを開示した。レビューのtransport層でreconnectが発生したが、レビュー自体は1回で完了し、
  やり直しはない（provenanceに記録）。
- M10-10（A01/B04）: Gate2 PASS / Gate4 FAIL。主要なbodyと、下部から上部への連続性は認識できる。
  20/50 mmの長方形の壁が複数位置に現れ、左側の余分な面や、外側への線状の点が残る。
  wheel/chassisの境界はにじむ。
- M10-09（A04/B01）とM10-08（A03/B05）: 同じsessionで、Gate2 FAIL / Gate4 FAIL（各自の凍結verdictと一致）。
- 同じsession内の比較: 5観点（coherence、wheel/chassis、duplication/smear、streaks、thin structures）
  すべてで、M10-10がM10-09より上位（両Capture）。悪化なし。
- L0/L1は、coherenceでM10-10より上位だった（context。L0/L1ともPASS/PASS）。
  L0/L1のverdictはsession間で揺れているので、Outcomeには使わない。

詳細は[blind-review.json](blind-review.json)と[blind-verdict-anonymous.json](blind-verdict-anonymous.json)。

## 仮説評価

- 観察: raw depthを与えると、geometryの見た目と、pose・scaleの数値が大きく変わった。
- 測定: blind Gate2はFAIL → PASS。blind Gate4はFAILのまま。学習で予測されるdepthは入力depthに近い
  （相対差の中央値3〜4%）。scale-free fitted scaleは1.24/1.28 → 0.96。
- 評価: H1は**部分的に支持され、強くは支持されない**。raw depth条件付けは、残存する失敗に大きく
  関わっていることを**示唆**する。ただし、pose、calibration、measured depthをすべて与えても、
  このMapAnything laneは必要なgateを満たさなかった。
- 交絡（本ablationでは分離できない）: depthの条件付けは、(1) metric depth scaleの供給
  （`ignore_depth_scale_inputs`も同時にFalse）と、(2) 画素ごとの形状情報、の両方を含む。
  M10-09ではscaleが24〜28%ずれていたので、観察された改善の一部または大部分は、(1)による
  scale整合の効果である可能性がある（仮説、未検証）。dense depthの形状誤差そのものの寄与とは区別できない。
- 仮説（未検証）: 残る重複面とghostは、最終的なdense出力の構成（複数viewの統合、解像度392×518、
  学習domain、細く対称な構造）に由来する可能性がある。

## 限界

- 32 viewsの単一frozen laneの結果。物理寸法の精度は検証していない。meshは作っていない。
- poseやdepthを使うlaneは、構造的にpose残差が小さくなる（契約上の非対称性）。数値Gate2のPASSだけで、
  geometryが修復された証拠にはならない。
- depth条件付けの効果は、metric depth scaleの供給と画素ごとの形状情報に分離できていない（上記の交絡）。
- **Gate3の基準、L0、L1は、条件入力に使ったdepthと同じARKit LiDAR sensor由来**。Gate3や、L0/L1との
  見た目の類似は独立した証拠ではない。L0/L1に対する優位性は主張しない。
- 公式K変換とPIL resamplingの間に、最大約0.16 depth pxの差がある。
- 凍結tierには無効なdepth画素がなかったので、無効値の扱いは実データで検証していない（単体testのみ）。
- MapAnythingの候補どうしは、同じmodel familyとして見分けられた可能性がある。
- M10-07（COLMAP 64 views・native解像度）とは条件が違う。B L0のcoverage過大評価のcaveatは継続する。

## 次の一手（凍結した規則に従う）

MapAnythingの条件付けablationを自動では追加しない。architectureレベルの判断のため、Roadmapに戻る。

## Artifact safety

RGB、raw/smoothed depth配列、confidence配列、native tensors、point clouds、renders、checkpoint、
private mappingはGit管理外（`results/m10/mapanything-arkit-depth-m10-10/`）。Gitで管理するのは
protocol、adapter、tests、compact evidence、hashes、review records、docsのみ。
