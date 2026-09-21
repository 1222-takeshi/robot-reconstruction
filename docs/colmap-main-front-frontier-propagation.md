# main-front remaining frontier の SfM support propagation（M3-02W）

Issue #59 は、#57 が再現可能に狭めた remaining frontier（19.7--22.0 s）だけを、既存の10 fps candidate poolから検証した。raw videoの再抽出、canonical selection、camera model、SIFT、matcher、mapper parameterの変更は行っていない。設定は #41 の fixed seed `20260921`、COLMAP 4.0.1、GPU SIFT exhaustive matching、incremental mapper、`SIMPLE_RADIAL`、shared intrinsics で固定した。

## #57 reference と時系列正規化

#57 の再現済み reference input は canonical 120 + 19.7 s + 23.9 s の122画像である。registered は108、2 model 30 / 78で、early側は19.7 sまで、later側はcanonical frame41（22.0 s）まで進んだ一方、frame37--40は未登録だった。

局所 support script はcanonical selectionだけのtimestamp mapでmodelを並べていたため、#57 supplementaryの19.7 s / 23.9 sも同じmapに明示的に統合する最小修正を加えた。`_chronological_models` はdirectory/model IDではなく全membershipのtimestamp範囲でearly/laterを決定する。テストは次を確認する。

- 19.7 s / 23.9 s supplementaryを含むmodelを正しい時系列位置へ並べる。
- canonical-only入力の既存順序結果を維持する。
- 入力model順を反転しても同じ結果になる。

従って、#59 のsupport集計はsparse directory順に依存しない。

再検証で、#57 supplementary `frame_000003_t000019_700000.jpg`（19.7 s）はcanonical frame36（19.5 s）とSHA-256 `436314ae451ac010dfc65a11a96f98af66dd7f41feb108ffe57f5b3db8343344`が完全一致することを発見した。これは追加viewpointではなくcontent duplicateである。#59はこの既存#57 inputを固定referenceとして、固有contentである19.9 s / 21.9 sの2枚だけを差分として比較したため、#57→#59の構造差をduplicate追加の効果とは解釈していない。一方、#57の19.7 sをsource-video由来の新しい幾何supportとする解釈はこのIssueでは支持しない。runnerは以後canonicalまたは他supplementaryとSHA-256重複する候補を拒否する。

## reused candidate pool と局所 graph

既存 `results/colmap/main-front/frontier-chain-v1/candidates/` のうち、19.7 s < t < 22.0 s、canonical timestamp以外の候補18枚を再利用した。local DBは #57 run-1 DBをSQLite backup APIで複製し、#57 supplementary anchor 19.7 s / 23.9 s、canonical frame35--44だけの既存featureを保持した。新規候補18枚だけを同じSIFT設定で追加し、`matches` / `two_view_geometries`をresetして30画像の局所matchingを行った。これによりsupplementary anchorのkeypoint indexは#57 `images.bin`のPoint3D associationと同一である。結果はignored `results/colmap/main-front/frontier-propagation-v1/local-graph-v4/` にある。

以下は選定判断に使ったrelevant verified edgeである。全てconfig `3`（非PLANAR_OR_PANORAMIC）であり、raw / verifiedはCOLMAP DBの`matches` / `two_view_geometries`行数である。19.7 s ↔ frame36だけは5,901 / 5,901 / config `6`で、PLANAR_OR_PANORAMICのためtranslation supportとしては使っていない。

| edge | raw | verified | config |
| --- | ---: | ---: | ---: |
| 19.7 s ↔ 19.9 s | 702 | 604 | 3 |
| 19.7 s ↔ frame37 (20.0 s) | 60 | 25 | 3 |
| 19.7 s ↔ frame38 (20.5 s) | 50 | 22 | 3 |
| 19.9 s ↔ frame37 | 153 | 89 | 3 |
| 19.9 s ↔ frame38 | 140 | 94 | 3 |
| frame37 ↔ frame38 | 106 | 57 | 3 |
| frame38 ↔ frame39 (21.0 s) | 371 | 280 | 3 |
| frame39 ↔ frame40 (21.5 s) | 244 | 127 | 3 |
| frame40 ↔ 21.8 s | 996 | 915 | 3 |
| frame40 ↔ 21.9 s | 662 | 560 | 3 |
| 21.8 s ↔ frame41 (22.0 s) | 356 | 259 | 3 |
| 21.9 s ↔ frame41 | 461 | 361 | 3 |
| 19.9 s ↔ 20.6 s | 141 | 99 | 3 |
| frame37 ↔ 20.6 s | 111 | 56 | 3 |
| frame38 ↔ 20.6 s | 2,217 | 2,174 | 3 |
| frame39 ↔ 20.6 s | 280 | 199 | 3 |
| 20.6 s ↔ 21.8 s | 70 | 19 | 3 |
| 20.6 s ↔ 21.9 s | 70 | 17 | 3 |
| 20.6 s ↔ frame41 | 45 | 15 | 3 |

## #57 modelへのPoint3D support

supportは、candidateと#57 registered imageのverified correspondenceのうち、registered側keypointが既存Point3Dを持つものを数えた。early/laterのPoint3D IDと座標系は独立であり、両側を同一trackとして合算していない。

- early側最大は19.9 sで、19.7 sおよびframe36への合計126 associated keypoints / 63 unique early Point3Dである（19.8 sは90 / 45、20.1 sは24 / 12、20.2 sは6 / 3）。
- later側は21.6 / 21.7 / 21.8 / 21.9 sで、それぞれ19 / 15、24 / 20、39 / 23、45 / 24（associated keypoints / unique later Point3D）である。
- 20.6 sだけが両側に値を持つが、early 2 associations / 1 unique Point3D、later 1 / 1に過ぎない。binaryな「両側あり」をbridge選択基準にせず、極めて弱い2D--3D supportとして扱った。

## minimal extension

[`configs/main-front-frontier-chain-v2.json`](../configs/main-front-frontier-chain-v2.json) は#57 v1 manifestを参照し、proven 19.7 s / 23.9 sを維持したうえで新たに19.9 sと21.9 sだけを追加する。追加候補は2枚であり、canonical selectionは変更しない。

| new candidate | 役割と必要性 |
| --- | --- |
| `frame_000005_t000019_900000.jpg` (19.9 s) | early endpoint supportが63で最大。19.7 sから604 verified、frame37/38へ89/94 verifiedで接続する。これを除くとearly modelからremaining canonical frontierへ向かう最大support endpointを失う。 |
| `frame_000025_t000021_900000.jpg` (21.9 s) | later endpoint supportが45で最大。frame40から560、frame41から361 verifiedで接続する。これを除くとlater modelへ到達する最大support endpointを失う。 |

canonical frame37→38→39→40のverified path（57 / 280 / 127）を用いるため、20.6 sを追加する必然性はない。選定chainの最弱edgeは19.7 s ↔ frame37の25 verified inliersであるが、19.9 sを入れるとframe37/38への89/94 inliersの補助経路が得られる。これはarbitrary thresholdではなく、endpoint Point3D support、verified bottleneck、時系列連続性、config種別を併せた最小選択である。

## controlled ablation と再現性

primary inputは#57の122画像 + 上記new候補2枚、計124画像である。構造的改善（frame37--40の登録）があったため、同一manifest・同一seedでrun 2を1回だけ実施した。

| metric | #57 reference | run 1 | run 2 |
| --- | ---: | ---: | ---: |
| input | 122 | 124 | 124 |
| model registrations | 108 | 116 (35 / 81) | 116 (35 / 81) |
| unique registered images | 108 | 115 | 115 |
| canonical unique registered | 106 | 111 | 111 |
| supplementary unique registered | 2/2 | 4/4 | 4/4 |
| model count | 2 | 2 | 2 |
| largest model | 78 | 81 | 81 |

frame37とframe38はearly 35-image model、frame40はlater 81-image modelに登録された。frame39は両modelに含まれるため、model registrationsの合計116に対してunique registered imageは115である。early/laterは依然2 modelであり、単一のcoherent modelへはmergeしていない。run 1 / run 2 はmodel membership、frame37--40の登録状態、supplementary登録が完全一致した。

Exact membershipは、early 35 = #41 early 29（frame001--027、029、036）+ canonical frame35 + 19.7 s + 19.9 s + frame37--039、later 81 = #41 later 73（frame045--117）+ frame41--044 + 21.9 s + 23.9 s + frame39--040である。従って`35 + 81 - frame39 = 115`で、frame39だけが2 sparse modelで重複する。

| model (membershipで対応) | run 1: points / observations / track / reprojection | run 2: points / observations / track / reprojection |
| --- | --- | --- |
| early 35 | 5,454 / 19,666 / 3.605794 / 1.023993 px | 5,454 / 19,666 / 3.605794 / 1.023993 px |
| later 81 | 9,947 / 34,799 / 3.498442 / 1.135756 px | 9,985 / 34,907 / 3.495944 / 1.135776 px |

All cameras are `SIMPLE_RADIAL`, 2160×3840, principal point `(1080, 1920)`. Focal / radial k are early `3353.168101 / 0.054930618` in both runs; later run 1 `3330.931213 / -0.005029556`, run 2 `3323.861615 / -0.005225272`. These secondary numeric changes are not treated as causal evidence. Runtime run 1 was feature 3.30 s, matching 66.35 s, mapper 83.74 s; run 2 was 3.03 s, 76.10 s, 122.96 s.

## Outcome

**B（#57を固定referenceとする限定的な結果）**: 既存10 fps candidateだけでremaining frontierは再現可能に縮小したが、early/later regionsは2 modelのままである。固有contentの19.9 s / 21.9 s supplementaryは登録され、canonical frame37--40もすべて少なくとも一方のmodelに登録された。しかしframe39の重複登録は2 independent reconstructionのmergeを意味せず、single coherent reconstructionを主張する根拠にはならない。19.7 s duplicateを含む#57 referenceのため、結果を「4枚の独立した追加source viewpointの効果」とは一般化しない。

## Validation

raw source video、prepared data、canonical selection、#41 controlled baseline、#53、#55、#57 v1 manifest/resultsは変更していない。candidate/local DB/ablation DB/sparse outputはすべて`results/**`配下のGit ignored artifactである。frame28、frame30、backside data、追加video抽出、camera/SIFT/matcher/mapper変更、global/sequential mapper、dense reconstructionは使用していない。

既存#57 compatibilityのため、今回の124-image runはduplicate guard追加前に実行済みである。guardを通す入力へ置換した再runは、このIssueの単一 controlled ablation規則に反するため実行していない。
