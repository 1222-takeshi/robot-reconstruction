# M10-09 ARKit pose + intrinsics MapAnything — Outcome C

## 目的

M10-08（RGB + ARKit metric pose）でも残ったghost/smearが、正確なcamera calibration /
ray geometryを追加すると修復されるかを、depthを使わないpaired ablationとして検証する。
次のdepth-conditioned laneで、measured depthの追加効果だけを分離できるようにする。

## 結論

#142の科学的Outcomeは **C**。A/Bとも、数値Gate2とblind Gate2/Gate4がFAILした。
同じblind sessionでは、M10-09とM10-08がすべての観点で同順位だった
（coherence、wheel/chassis、ghost/smear、streaks、thin structures）。悪化はない。
calibrationの条件付けで、必要なgeometryは修復されなかった。H1は支持しない。
自動tuningは行わず、本Issueではdepthも追加しない。#126は継続する。

## Paired ablationの範囲

- 変更点: `intrinsics`（absent → frozen ARKit Kを公式preprocessingで変換したもの）、
  `ignore_calibration_inputs`（True → False）。
- 不変: RGB frame・bytes・処理後のpixel/tensor、ARKit poseの入力と変換、`is_metric_scale`、
  pose flags、model/source/環境、推論設定、mask/edge/confidence、candidate構築、
  evaluator/baseline/ROI。機械生成の[paired-invariants.json](paired-invariants.json)と、
  64 framesについての[preflight.json](preflight.json)で確認した
  （RGBはintrinsicsの有無でpixelが同一。M10-08の経路ともtensorが同一だが、M10-08のrun logには
  RGB hashがないため、比較相手はhash不変の凍結コードを再実行した結果。poseはM10-08の
  保存入力とbyte一致）。
- 提供しない: 外部ray_directions、depth、LiDAR、TSDF、外部scale fit。

## Intrinsicsのsource semanticsとK変換

- MapAnythingは、ネットワーク入力画像（518×392）のOpenCV規約（整数pixel中心）のKを期待する。
  内部で単位ray_directionsに変換され、ray encoderに入る。
  `ignore_calibration_inputs=False`で変わるのは`ray_dirs_prob`だけ。
- ARKit Kは、同じframe・同じrecordの`camera_intrinsics`を使う。M9規約（col+0.5）なので、
  cx,cyから0.5を引いてOpenCV規約にした（M10-02の`open3d_camera`と同じ規約）。
- 変換には、pinned公式の`crop_resize_if_necessary(image, (518,392), intrinsics=K)`を
  そのまま使った。scale_finalは0.27222223（等方）、resize後は522×392、crop位置は(2,0)。
  numpyで再現した計算と公式出力の一致（1e-9以内）と、RGBのpixel同一性は、
  run中にもframeごとに検査してfail-closedにしている。
- 公式のK変換と実際のPIL resampling（水平方向の倍率は522/1920）には、画像の左右端で
  最大約1/3 pxの差がある。protocolの規則に従い、公式の変換をそのまま使った。
- Ray等価性test: principal point、画像中心、四隅、非対称な点のそれぞれで、公式K変換が
  前提とするpixel対応の下では、rayの差が1e-12未満だった。実際のPIL resamplingに対しては、
  上記の最大約1/3 pxのずれがある。focalの誤り、cropの誤り、W/Hの入れ替え、
  半pixelの誤りを検出できることも確認した。
- orientation: JPEGにEXIF orientationはなく、画像は1920×1440のlandscape。
  docs/iphone-capture.mdの規約、M10-02 L0/L1の成功、M10-08が予測した主点との
  1〜3 pxの一致からも整合している（[orientation-consistency.json](orientation-consistency.json)）。

## Protocolと実行

- Precommit `33cd961`、SHA-256 `57a71039…b71ea965`。
- 凍結前に独立レビューを2 round行い、IMPORTANT 3件はいずれも凍結前に修正した
  （Outcomeを同じsession内の比較で判定する規則、captureごとの悪化の記録）。
  内容は[review-prefreeze.json](review-prefreeze.json)。
- Smokeは1回だけ（SUCCESS、reserved 7.89 GiB、total 9571 MiB）。
- Canonical runは4回のみ。詳細は[execution.json](execution.json)。

## 結果（measured、M10-08 → M10-09）

| 指標 | A M10-08 | A M10-09 | B M10-08 | B M10-09 |
| --- | ---: | ---: | ---: | ---: |
| Pose RMS m | 0.056901 | 0.067705 | 0.069803 | 0.073856 |
| Rotation residual median deg | 3.1833 | 2.9237 | 2.4494 | 2.3260 |
| Scale-free fitted scale | 1.183863 | 1.239166 | 1.257146 | 1.280335 |
| Sector coverage | 1.0 | 1.0 | 0.967593 | 0.972222 |
| Largest component | 0.995318 | 0.995610 | 0.998064 | 0.998414 |
| Isolated voxel fraction | 0.005936 | 0.004879 | 0.005959 | 0.006364 |
| Learned metric_scaling_factor | 0.347234 | 0.350610 | 0.343593 | 0.353073 |
| 予測fx / ARKit fx（中央値） | 1.138 | 1.048 | 1.132 | 1.047 |
| Inference s | 6.326 | 6.199 | 6.201 | 6.274 |
| Peak reserved GiB / total MiB | 7.814 / 9470 | 7.893 / 9571 | 7.814 / 9470 | 7.893 / 9571 |

M10-08の値は、不変のM10-08 result/run logとnative intrinsicsから読んだ（再実行はしていない）。

## Gate

| Gate | Capture A | Capture B |
| --- | --- | --- |
| 1 | PASS（642 artifacts byte-identical） | PASS（同） |
| 2 | FAIL（数値FAIL: RMS 0.0677 m, scale 1.239 / blind FAIL） | FAIL（数値FAIL: RMS 0.0739 m, scale 1.280 / blind FAIL） |
| 3 | NUMERIC_CRITERION_MET（Gate2 FAIL後は主張に昇格しない） | 同 |
| 4 | FAIL（blind） | FAIL（blind） |
| 5 | N/A: no mesh | N/A: no mesh |

詳細は[final-gates.json](final-gates.json)。

## Blind paired review

- 各Captureで5候補（M10-09、M10-08、M10-06、M10-02 full L0、M10-02 full L1）を匿名化した。
  calibrationやposeの条件付けの有無、ablationの存在は、reviewerに伝えていない。
- Sheet、nonce付きmapping hash、promptを`41d0807`でcommitし、verdictを`052ff5f`で凍結してから
  mappingを開示した。
- M10-09（A03/B04）: Gate2 FAIL / Gate4 FAIL。交差する壁状・面状の成分と長い孤立線があり、
  wheel/chassisの境界が埋もれている。線そのものは比較的明瞭だが、bodyとしての接続が不整合。
- M10-08（A01/B05）: 同じsessionでGate2 FAIL / Gate4 FAIL（M10-08自身の凍結verdictと一致）。
- 同じsession内の比較: 5観点すべてでM10-09とM10-08は同じgroup（tied）。
- Context（Outcomeには使わない）: 前回のsessionと比べると、M10-06のGate4（FAIL → INCONCLUSIVE）と
  L0のGate4（A PASS / B INCONCLUSIVE → 両方FAIL）が変わった。reviewerによる揺れとして記録する。
  L1は両sessionでPASS。

詳細は[blind-review.json](blind-review.json)と[blind-verdict-anonymous.json](blind-verdict-anonymous.json)。

## 仮説評価

- 観察: ARKit Kを与えると、学習で予測されるfocalがARKitに近づいた
  （予測/ARKitの比は約1.14 → 約1.05）。回転残差もわずかに減った。
- 測定: 一方でpose RMSとscale-free scaleの誤差は、M10-08よりわずかに大きくなった。
  ROI指標はほぼ同じ。
- Blind: 同じsession内で、M10-08と区別できない（全観点tied、両方FAIL）。
- 評価: 凍結した規則により、H1は支持しない。検証したのは「ARKit Kを条件として与えること」の
  効果で、正しいcalibrationが保証された状態のgeometryではない。出力のrayとintrinsicsはモデルの
  予測のままで、予測focalは与えたKよりまだ約5%大きい。
- 仮説（未検証）: calibrationの誤推定は、残っているghost/smearの主因ではない可能性がある。
  残る不整合は、denseなdepth/pointの予測そのもの（解像度392×518、
  学習domain、細く対称な構造）に由来する可能性がある。measured depthでの検証が必要。

## 限界

- 32 viewsの単一frozen laneの結果。物理寸法の精度は検証していない。meshは作っていない。
- 公式K変換とPIL resamplingの間には最大約1/3 pxの差がある。
  ARKitの0.5 px pixel中心規約は、文書化されたsub-pixelの仮定である。
- ARKitのpose/Kは検証済みのreferenceだが、ground truthではない。
- intrinsicsを与えても、出力のcalibrationはモデルの予測のまま（予測fx/ARKit fxは約1.05）。
  calibrationを強制した状態のgeometryは検証していない。
- Blindでは、MapAnythingの3候補が同じmodel familyとして見分けられた可能性がある。
  context候補の判定にはsession間の揺れがあった。
- M10-06のrenderはscaleが約7.5倍ずれており、context専用。
- M10-07（COLMAP 64 views・native解像度）とは条件が違うため、同じ条件の比較として読まない。
  B L0のcoverage過大評価のcaveatは継続する。

## 次の一手（1つだけ、開始しない）

**RGB + ARKit pose + ARKit intrinsics + ARKit depth** のMapAnything laneを、
別Issue・別protocolとして凍結し、M10-09とのpaired ablationとして評価する
（measured depthの追加効果を分離する）。

## Artifact safety

RGB、native tensors、point clouds、renders、checkpoint、private mappingはGit管理外
（`results/m10/mapanything-arkit-intrinsics-m10-09/`）。Gitで管理するのはprotocol、adapter、
tests、compact evidence、hashes、review records、docsのみ。
