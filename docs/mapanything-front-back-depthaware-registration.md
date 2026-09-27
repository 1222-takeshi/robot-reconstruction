# M7: depth-aware front/back Sim(3) 再評価

Issue #112 は、#108 の nearest synthetic-Point2D 対応付けだけを、#110 で
固定した per-view GLB 可視面マッピングに置き換え、backside → main-front の
Sim(3) が独立した image-pair group に一般化するかを評価した。再推定は
完了したが、変換は受入れ条件を満たさなかった。これは二候補の物理的矛盾や
CAD 精度を示すものではない。

## 固定した入力と背景診断

追跡対象は #110 の118件の Fundamental-matrix verified feature match（最小
8 inlier 条件を通過した12 image-pair group）である。この座標・match identity
は、保存された#108 sidecar identityの回復ではなく、記録済みmatching
protocolからの決定的再生成である。下限gate未満の28件は除外した。

対応点固定ファイルは
`configs/mapanything-front-back-depth-correspondences-v1.json`。SHA-256:
`6aae88764ecd0534523003077807c4d527433cb1c5094698df9f51f7b81574df`。
96件は bilateral mapping 成功、うち92件だけが両側で局所安定。残る4件は
secondary diagnostic用としてmanifestに保管し、primary fitには入れなかった。

92 stable observation の座標組を、front/back 候補world座標の各成分を小数点
以下8桁に丸めて連結したkeyで重複判定した。重複recordはlexicographically
minimum `(pair_group, match_id)` を代表にし、residualによる除外はしていない。
結果は77 estimator pair、15重複record除外、front側のunique coordinate 65、
back側75。全12 image-pair groupは残った。すべての元recordとduplicate由来は
manifestに保持されている。

Sim(3) residualを計算する前に、全92件について処理画像の5×5 patch RGB/HSV、
連続green-chroma値、feature crop、対応triangleのnormalと二辺隣接ring内の
局所PCA平面性を記録した。画像だけからrobot/backgroundを確実に分類できる
根拠はなかったためcategoryは付けず、点を手動で除いていない。事前auditの
SHA-256は `8d1fe314d229a8a7b362e809eebe2b8850c6437b2656881b58a424e3f839cc83`。
画像crop一覧には緑色のgrid状作業マットに見える領域と、色・印刷模様の異なる
領域が両方含まれる。これはsemantic object labelではない。

## 固定した推定・validation条件

方向は `p_front = s * R * p_back + t`。#108と同じ4-fold image-pair group
分割 `int(SHA256(front_filename + "|" + back_filename)[:8], 16) % 4` を使い、
各foldで残り3foldをfitし、held-out groupで評価した。推定器はseeded
3-point NumPy RANSAC + Umeyama consensus refit、10,000 iterations、seed 108。
scaleは正、回転はdet(R)=+1としreflectionを許さない。

held-outはimage-pair group単位であり、独立landmark単位ではない。post-fit監査で
重複処理後77行の座標を同じ8桁規則で照合したところ、frontの9座標key / 19観測、
backの2座標key / 4観測が複数foldに跨っていた。一方、同一front/back 3D-pair
keyがfoldを跨ぐ例は0件。よって以下の評価は「group-held-outだが、単側3D位置の
共有依存が残る」と解釈し、完全に独立なholdoutとは主張しない。この依存は
held-out結果の独立性を弱めるため、登録受入れをさらに慎重にする要素である。

inlier radiusはmain-front 1–99 percentile mesh diagonal 11.867107127091222
任意単位の1% = 0.11867107127091223。これは#108との比較用 estimator 設定であり、
物理精度/CAD閾値ではない。front/backのRANSAC degeneracy guard extentも#108
reportから引き継いだ。Sim(3)計算は凍結manifestのhashを検証し、raw DBや候補
モデルには書き込まない。

## 4-fold結果

すべてのresidualはmain-front robust extentで正規化したcandidate arbitrary
unitsである。fit行数はexact duplicate処理後の77件をfoldで分けた値。

| Fold | fit pairs / groups | fit consensus pairs / groups | held-out pairs / groups | held-out median / p90 / p95 / max |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 63 / 10 | 27 / 5 | 14 / 2 | 0.1234 / 0.2070 / 0.2164 / 0.2194 |
| 1 | 46 / 8 | 10 / 3 | 31 / 4 | 0.0049 / 0.1961 / 0.2402 / 0.2683 |
| 2 | 56 / 8 | 20 / 4 | 21 / 4 | 0.0571 / 0.2016 / 0.2128 / 0.2218 |
| 3 | 66 / 10 | 27 / 5 | 11 / 2 | 0.0918 / 0.1771 / 0.1797 / 0.1822 |

Consensus内のnormalized fit residual median / p90 / p95 / max:

| Fold | median / p90 / p95 / max |
| ---: | ---: |
| 0 | 0.00167 / 0.00242 / 0.00269 / 0.00474 |
| 1 | 0.00071 / 0.00382 / 0.00386 / 0.00391 |
| 2 | 0.00136 / 0.00230 / 0.00277 / 0.00431 |
| 3 | 0.00169 / 0.00610 / 0.00718 / 0.01292 |

#108比較値はcanonical `registration-analysis.json` から取得した。

| Fold | #108: fit / groups, consensus | #108 held median / p90 / p95 | #112: fit / groups, consensus | #112 held median / p90 / p95 |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 37 / 9, 6 | 0.1960 / 0.2447 / 0.2760 | 63 / 10, 27 | 0.1234 / 0.2070 / 0.2164 |
| 1 | 29 / 7, 5 | 0.1849 / 0.2250 / 0.2503 | 46 / 8, 10 | 0.0049 / 0.1961 / 0.2402 |
| 2 | 31 / 8, 4 | 0.0908 / 0.2549 / 0.2894 | 56 / 8, 20 | 0.0571 / 0.2016 / 0.2128 |
| 3 | 41 / 9, 5 | 0.1606 / 0.1970 / 0.2051 | 66 / 10, 27 | 0.0918 / 0.1771 / 0.1797 |

depth-aware mapping後、held-out median/p90/p95は4foldすべてで#108より小さく、
fit consensusは4–6件から10–27件に増えた。fold変動も大幅に小さくなった:

- scale: `1.641, 1.528, 1.638, 1.606`。fold 0比の最大絶対相対差 6.88%
  （#108 4.18）。
- rotation: fold 0からの最大角度 3.83°（#108 154.52°）。
- translation: fold 0差の最大値 0.0312 main-front extent（#108 0.3528）。

この改善はmapping identityが#108より良くなったことを示す。しかし各held-out
groupの残差は均一ではない。例えばfold1では18件の
`frame_000105...|frame_000001...` groupのmedianが0.0031なのに対し、別group
`frame_000105...|frame_000019...` はmedian 0.2402。fold0でもheld-outの2 group
medianは0.1721と0.0522である。したがって高いfold-aggregate支持を全groupに
一般化した結果とは見なせない。

## コンセンサス支持・背景監査

4foldのRANSAC fit consensus group数は3–5だったが、stored final transformを
radiusで再評価した支持では最大groupの比率が0.59–0.80。fold2では20件中16件が
一つのimage-pair group、さらに4件中3件が同じfront viewを使う関連groupにある。
これは独立view/groupに広く分散した支持ではない。

全77 estimator pairの3D支持はfront/backそれぞれ35/30個の8³ cellを占め、PCA
standard-deviation ratiosは`[1, 0.427, 0.207]` / `[1, 0.396, 0.165]`。
一方、各foldのfinal-transform threshold supportはfront 3–7 cell、back 3–7 cellに
留まり、PCA ratiosの第3軸はfront 0.0065–0.0134、back 0.0058–0.0239だった。
対応triangleの二辺隣接ring local planarity lambda-min/lambda-max medianは
front 0.0058–0.0062、back 0.0075–0.0079。薄い面状の局所支持を示すが、それが
作業マットかロボット表面かを単独で同定する指標ではない。

画像のみのgreen-chroma中央値はfront 0.071、back 0.079。連続色値とfit-consensus
cropの目視から、robot-onlyともmat-onlyとも分類できない。背景のみのtransformと
断定することもできないが、ロボットの複数領域にまたがる広い支持だと確認でき
ないため、背景/単一面に支配されていないという受入条件を満たしたとは言えない。

既存RANSAC関数の返却maskはconsensus再fit後のtransformに対する再評価と完全に
一致しない場合があった。fold 3は返却mask count 27に対し、保存済みfinal
transformのradius再評価は26。これは新方式で推定をやり直したものではなく、
同じ保存transformに対するpost-fit diagnosticであり、base reportと併記している。
本結果のconsensus residual表は返却maskに基づく。これはfit residualの解釈上の
注意点として保持する。

## 結論

**Outcome C — depth-aware mappingは#108の幾何写像曖昧さを減らしたが、物体の
front/back登録を正当化するSim(3)には至らなかった。**

変換は#108より大幅に安定し、held-out統計も改善した。しかしheld-out group間の
ばらつきが残り、fit支持は少数のpair group・薄い面状領域に集中している。
green work mat/gridの影響を除けた、あるいはconsensusがrobot-onlyであるという
独立根拠はない。したがって登録ゲートは不合格とし、変換を採用しない。

- 受入れSim(3)、`configs/mapanything-front-back-registration-v2.json`、mesh overlap、
  transformed camera、combined renderは作成していない。
- main-front/back候補とそのworld frameは別々の任意scaleのまま保持する。
- combined candidateは未成立。物理測定は今は不要。
- metric/CAD accuracy、scale、物理pose ground truthについて主張しない。

ignored outputは
`results/mapanything/front-back-registration-depthaware-v1/` にある。
fit結果は`depthaware-sim3-analysis.json`、同一transformを使うper-group / support
再評価は`postfit-support-audit.json`。事前image-only auditは
`background-audit/`内のcontact sheetとJSON。source candidates、#110 canonical
artifacts、#73 sparse 5 files、Capture B DB/WAL/current SHMのfilesystem hashesは
前後一致。raw Capture A/B SQLiteは開いていない。

## 次の一手

追加のSim(3) tuningはしない。次は既存画像を用いた一回限りの、人手で
consensus featureをfull image上のロボット剛体面と背景に分類する独立auditを提案
する。これで登録支持がobject-derivedか判断する。実施はこのIssueの範囲外。
