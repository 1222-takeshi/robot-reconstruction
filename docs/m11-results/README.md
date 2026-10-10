# M11 Metric-Anchored Classical Reconstruction — final summary

## 目的

M10で最もgeometryの整合性が高かったCOLMAP reconstructionを、同一frameのARKit metric camera
trajectoryだけをanchorとしてmetric worldへ移し、高精細なclassical geometryとARKitのmetric情報を
組み合わせるarchitectureが成立するかを、geometry fittingなしで検証する。

## 結論（architecture decision）

**metricize済みCOLMAPを、M11が確立したmetric-anchored classical geometryとして採用する。
ARKit LiDARのdepthをCOLMAPへfusionする案は、凍結したpolicyの下で拒否する。**

- 採用: COLMAP SfM/MVS（M10-07、Outcome A）のgeometryを、ARKitのcamera trajectoryだけから推定した
  1つのSim(3)で、captureごとにARKit worldへ移したもの（M11-01、Outcome A）。held-outのcameraの
  軌跡を、translationの中央値約3.5 mm、orientationの中央値0.44〜0.67°で再現した。
  ARKitの役割は、metric scaleとglobal frameのanchor（軌跡）である。
- 拒否: LiDAR depthとのfusion（M11-02、Outcome B）。**凍結したpolicyの下で**、Bのcaptureでcellごとの
  AGREE割合が基準を下回り（FIT 0.662、HELD-OUT 0.682、基準0.70）、R6が許すLiDARの追加cellは0だった。
  この「0」は、R6が全特徴量のconsistent（AGREE ≥ 0.8）を要求し、depthにそのようなbinが存在しない
  ことによる**構造上の帰結**であり、LiDARが無価値だという測定結果ではない（M11-02のREADME参照）。
- MapAnythingは当面、非主系統（M10の決定）のまま。

| Issue | 内容 | Outcome | PR |
| --- | --- | --- | --- |
| #147 M11-01 | COLMAPをARKit軌跡でmetricize（FIT-onlyのSim(3)、held-out検証） | A | #148 |
| #149 M11-02 | metricize済みCOLMAPとARKit depth/TSDFを比較し、hybrid policyを凍結 | B（fusion拒否） | #150 |

## 何が確立され、何が確立されていないか

確立: 同一frameの軌跡の対応だけで、COLMAPの任意scaleのgeometryを、ミリメートル級の整合でARKit worldへ
移せる。変換後のgeometryは、ARKit depthと全体として整合する（robot band内の全geometryの補足比較で、COLMAPの点の99%以上が、L0の点の1 voxel（10 mm、最悪で約3.5 cm）近傍にある。記述的な比較であり、点の約半分は支持面の近く）。

未確立: 寸法精度（物理計測が必要）、最終mesh品質（Gate5はN/A）、A/B fusion（Aは通常の向き、Bは裏返しで、
ARKit worldが別）、fusionが有用でないという一般的な主張。cellごとのdepth比較（τ = 3 cm）の
AGREEは56〜72%で、不一致のcellの約8割以上が、ARKit confidence 0または1のcellである。ロボット本体（支持面から
6 cm超）だけで見るとAGREEは約0.65にとどまり、BOTHのcellでの差の中央値は約−1.2 cm（COLMAPが手前）の
系統的なoffsetがある（原因は未分離: COLMAPのscale、LiDARのbias、またはその両方）。Bの軌跡の終端のcamera（frame 352、360）は、ARKitと5〜6 cm合わない（localな不確実性）。

## Roadmapへの既知のリスク

1. 凍結したR6の規則は、構造的にaddableなcellを0にした。LiDARの価値を問い直すには、規則または閾値の変更
   （凍結protocolの変更）が必要で、本マイルストーンの範囲外。
2. ロボット本体で約−1.2 cmのoffsetとAGREE約0.65がある。寸法を主張する前に、offsetの原因を分離する必要がある。
3. Bの軌跡の終端のcamera（frame 352、360）は、局所的に5〜6 cm合わない。

## 次のphaseに進む条件、またはRoadmapへ戻る理由

M11の問い（metric-anchored classical architectureが成立するか）には答えが出た。次に必要な判断は、
M11の範囲を超える（人間 / Roadmap Directorが決める）:

1. 寸法の検証（物理計測または既知の寸法による検証）。新しい科学的入力が必要。
2. meshへの変換（Gate5）と、meshとしての品質評価。
3. A/B（正向き・裏返し）の統合は、別captureの座標系のregistrationを要する。

## Artifact safety

RGB、COLMAP DB/workspace、点群、depth/confidenceの配列、render、ARKit capture packageはGit管理外。
Gitに入るのはprotocol、policy、コード、tests、compactな指標、hash、review記録、docsのみ。
