# M11-02 metricized COLMAP vs ARKit depth/TSDF — hybrid policy frozen, fusion rejected (Outcome B)

## 目的

metricize済みCOLMAP（M11-01）とARKit depth / TSDFの相違を評価し、実際のfusionの前に、
どのgeometry sourceをどの領域で信頼するか、disagreementの扱い、評価指標、fusionに進む条件と
拒否する条件を、事前に凍結する。M11-02ではfusion、mesh化、geometryの書き換えを一切行わない。

## 結論

#149の科学的Outcomeは **B**: policyを凍結し、**fusionを拒否する**。凍結した規則による判定は
「FIT/HELD-OUTで分類は安定（stable）だが、sourceの互換性の条件を満たさない」であり、
Bのcaptureで、cellごとのAGREE割合が基準0.70を下回った（FIT 0.662、HELD-OUT 0.682。Aは0.705 / 0.725）。
さらに、R6が許す「追加してよいLiDARのcell」（addable）が、両captureのFIT・HELD-OUTですべて0だった。
凍結した次手の規則により、新しいfusion experimentは作らず、M11の最終architecture decisionを記録して
M11を閉じる。この結果は、COLMAPのgeometryが誤りだという主張ではない（下記の解釈と限界）。

## 手順と順序の証拠（凍結protocolどおり）

- Protocol precommit `aba64e6`（SHA-256 `6b202f22…1d1d`）。凍結前にOpusを含む独立レビューを3 round行い、
  BLOCKING 1 / IMPORTANT 6を、いずれも凍結前に修正した（[review-prefreeze.json](review-prefreeze.json)）。
- `derive` はFIT cameraのview（A 48、B 47）だけを読み、policyを1回だけ書いた（commit `aba64e6`で実行）。
- policyを `9e9b480`（02:14:59 JST）でcommitしてから、`validate` がHELD-OUTのview（A 16、B 15）を
  読み始めた（17:15:01 UTC = 02:15:01 JST）（[freeze-order.json](freeze-order.json)）。
- `reproduce` が、policy・validation・保存した判定を再計算して、byte一致を確認した
  （[reproducibility.json](reproducibility.json)）。

## 導出したpolicy（FIT viewのみ、[configs/m11-02-hybrid-policy-v1.json](../../configs/m11-02-hybrid-policy-v1.json)）

- 一致の閾値 τ = **3.0 cm**（floor）。clean subset（confidence 2、入射角 ≤ 45°、depth不連続から3 cell以上）の
  94,056 cellで、COLMAP−LiDARの差のrobust σ = 8.85 mm（3σ = 26.5 mm、floorで3 cm）。clean subsetの
  差の中央値は −10.4 mm（COLMAPのほうが手前）。HELD-OUTで同じ規則を適用して再導出したτも3.0 cm。
- Trust table（FIT、BOTHのcellでのAGREE割合）: confidence 2は0.813（consistent）、confidence 1は0.744、
  confidence 0は0.484（unreliable）。depth 0.4〜0.8 mは0.411（unreliable）、depth 0.4 m未満は0.715。
  depth不連続から2 cell未満は0.491（unreliable）、入射角はいずれも0.65〜0.72（uncertain）。
- Cellの分類（FIT、counted cell: A 379,843 / B 355,689）:

| 分類 | A | B |
| --- | ---: | ---: |
| AGREE | 64.0% | 56.4% |
| 不一致（COLMAPが手前 / 奥） | 16.2% / 10.5% | 18.4% / 10.4% |
| COLMAPのみ（LiDARがさらに奥） | 6.9% | 6.9% |
| LiDARのみ | 2.5% | 8.0% |
| うちaddable（R6） | **0%** | **0%** |

- EXCLUDED（約29%: A 158,191 / B 139,960 cell）は「分類できなかったcell」ではない。レビューでの再計算により、
  100%が「COLMAPのrobot band点がある一方、LiDARの命中点が支持面の除外高さ（1 cm）以下にある」cellで、
  depthはτ以内で一致している。凍結した規則（robot bandのLiDAR点だけをBOTHに数える）により、
  AGREEにもBOTHにも数えられていない。これらをAGREEに含めると、AGREE割合は0.798（A）/ 0.769（B）になる
  （事後の再計算。凍結した判定には使っていない）。量子化境界のcell（表に載せない）はA 23,013 / B 36,551。
- カメラのflag: Bのframe 352と360（M11-01で観測した終端のcamera、残差5〜6 cm）が、規則で
  自動的にflagされた。この2台のAGREE割合は0.577と0.460で、flagされていないcameraの中央値0.687より低い。
  Aにはflagされたcameraはない。

## HELD-OUTでの確認（[validation.json](validation.json)）

| 指標 | A | B | 基準 |
| --- | ---: | ---: | --- |
| AGREE割合（BOTHのcell）FIT / HELD-OUT | 0.705 / 0.725 | 0.662 / 0.682 | ≥ 0.70（各capture、FITとHELD-OUT） |
| groupごとの割合の差（最大） | 0.031 | 0.025 | ≤ 0.05（安定） |
| τの再導出 | 3.0 cm | 同左 | 差 ≤ 1 cm（安定） |
| addable LiDARのみのcell | 0% | 0% | ≥ 3%（同じcaptureでFITとHELD-OUT） |

安定性の規則は満たす（Cではない）。互換性（Bのcaptureで不足）と追加価値（0）を満たさないので、
凍結した優先順位（D → C → B → A）により **B**。

## 補足の比較（記述のみ、判定に使わない、[supplementary.json](supplementary.json)）

robot band内の全geometry（L0は全frame、L1は全frameから作られているので、導出・安定性・判定には使っていない）:

| 指標（10 mm voxel、1 voxel近傍） | A | B |
| --- | ---: | ---: |
| COLMAPの点のうちL0が近傍にある割合 | 99.4% | 99.4% |
| L0の点のうちCOLMAPが近傍にある割合 | 99.7% | 98.8% |
| L1の頂点のうちCOLMAPが近傍にある割合（1 / 2 voxel） | 95.9% / 98.1% | 87.6% / 92.5% |

全体のgeometryとしては、COLMAPとL0の大半の点が、1 voxel（10 mm）の近傍で一致している（許容は最悪で約3.5 cm、典型的には1〜2 cm。支持面の近くの点を含み、本体だけのcm単位の一致を示すものではない）。L1の頂点は疎（約6,000点）なので、「COLMAPの点のうちL1が近傍にある割合」（A 39%、B 54%）は、頂点の密度の違いを反映し、一致の指標にならない（表では省いた）。

## 解釈（観察・測定・仮説の分離）

- 測定: cellごとのdepth比較では、τ = 3 cmでAGREEは56〜72%にとどまる。BOTHのcellでの差の中央値は
  約−1.2 cm（COLMAPが手前）。不一致のcellのうち、ARKit confidence 0が50%（A）/ 44%（B）、
  confidence 1が38% / 42%、confidence 2は12% / 14%を占める（FITの再計算）。confidence 2のcellでは、
  AGREEは0.81（pooled）。
- 測定（事後の記述統計、policyにも判定にも使っていない）: BOTHのcellを、LiDARの命中点の支持面からの高さで分けると、
  1〜3 cmでAGREEは0.88、3〜6 cmは0.62（A）/ 0.48（B）、ロボット本体（6 cm超、cellの59% / 69%）は
  0.649 / 0.648。つまり、cellごとのAGREE割合は、支持面の近く（一致しやすい）の寄与で押し上げられており、
  本体だけではさらに低い。
- 測定（補足の比較、記述のみ）: robot band内の全geometryでは、COLMAPの点の99.4%が、L0の点の1 voxel
  （10 mm）近傍にある。1 voxel近傍は、最悪で約3.5 cm、典型的には1〜2 cmの許容に相当する。
  また、点の約半分は支持面の近くにあり、L0は密な点群である。したがって「約1〜2 cmの水準で同じ表面を
  表している」ことを示唆するが、本体だけのcm単位の一致を示すものではない。
- 評価（凍結した規則どおり）: 規則の互換性の基準はBで満たされず、addableなLiDARのcellは0なので、
  fusionは拒否される。
- 仮説（未検証）: cellごとの不一致の一部は、LiDARのcellごとのノイズ・混合pixel・z-bufferの最小値の偏りと、
  約−1.2 cmの系統的なoffsetに起因する可能性がある。offsetの中央値を除くとAGREEは0.758（A）/ 0.723（B）に
  なり、互換性の判定はこのoffsetに敏感である（FITでのBの不足は0.038、HELD-OUTでは0.018）。どちらが正しいのか（COLMAPのscale、
  LiDARのbias、またはその両方）は、本Issueでは分離していない。
- 構造上の限界（事前に気づけなかった設計上の欠陥）: R6の追加価値は、4つの特徴量のbinがすべてconsistent
  （AGREE ≥ 0.8）であることを要求する。BOTHのcellの約90%はdepth 0.4 m未満のbin（AGREE 0.715）に
  入るので、**depthのconsistentなbinは存在せず、trustedなcellは構造的に0**だった。つまり「addableなLiDAR
  cellが0」は、LiDARが無価値だという測定結果ではなく、凍結した規則の帰結である。また、追加価値が正になるには
  近距離のAGREEが0.8以上であることが必要で、これは互換性の基準0.70より厳しく、結果として判定は
  全体のAGREEが0.8に届くかどうかで、ほぼ決まっていた。
- したがって、本結果が支持するのは「凍結したpolicyの下では、LiDARをCOLMAPにfusionする根拠はない」
  ことであり、「LiDARが無価値」「COLMAPが不正確」という主張は支持しない。

## 解釈にかかわる要点（レビューを踏まえた整理）

- 凍結した規則の下でのOutcomeはBで、判定自体は一意に決まる。
- ただし、その根拠のうち、（1）追加価値の0は構造上の帰結、（2）AGREEには支持面の近くの一致が含まれる、
  （3）互換性は系統的な約−1.2 cmのoffsetに敏感、という3点は、「LiDARは有用でない」「COLMAPは不正確」という
  一般的な結論を支えない。支持できるのは、「凍結したpolicyの下では、LiDAR depthをfusionする根拠は得られなかった」
  ことと、「ロボット本体のcellごとのAGREEが約0.65にとどまり、約−1.2 cmのoffsetがある」ことの2点である。

## 限界

- AGREEの閾値（τ = 3 cm、互換性0.70）は、事前の推定（M11-01の5 cm以内の割合約0.9）に基づく。実際の
  割合は0.66〜0.72で、Aは基準の直上（0.705、HELD-OUT 0.725）、Bは**FITの時点で**（0.662）、HELD-OUTでも
  （0.682）下回った。規則は凍結済みなので変更していない。
- 導出の実行時に、私が手で書いたprotocol hashが一度だけ誤っていた。スクリプトはhash不一致で実行を拒否する
  ので、誤ったhashで実行された処理はなく、実行したのは正しいhash（`6b202f22…`）だけである。
- HELD-OUTは、COLMAP geometry・ARKit depth・L0・L1から独立ではない（すべて全frameから作られている）。
  HELD-OUTの安定性は、viewのsamplingに対する安定性であり、未知のデータへの汎化ではない。
- ARKit depth、L0、L1は同じLiDAR sensor由来で、独立した証拠ではない。
- 寸法精度は、物理計測がなく、未検証。meshは作っていない。A-to-B registrationもない。
- z-bufferはrobot bandのCOLMAP点だけで作る（M11-01は全ROI点）。dense surfaceの穴から奥の面が見えると、
  COLMAPが奥のcellが増える可能性がある。

## Artifact safety

RGB、COLMAP DB/workspace、点群、変換後の点群、depth/confidenceの配列、render、ARKit capture packageは
Git管理外（`results/m11/`）。Gitで管理するのはprotocol、policy、コード、tests、compactな指標、hash、
review記録、docsのみ。
