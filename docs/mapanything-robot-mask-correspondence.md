# M6: robot-only マスクによる front/back 対応点取得評価（#116）

#114 では、#112 の最終変換を支持した対応のうち 74/83（89.16%）が
BACKGROUND_BACKGROUND で、ROBOT_ROBOT は 92 件中 2 件だった。#116 は、
特徴検出をレビュー済みのロボットマスク内に限定したとき、ロボット固有の
cross-capture 対応が得られるかを測定した。Sim(3)・3D 位置合わせは行っていない。

## 結果（Outcome C）

事前に固定した判定基準により **Outcome C — masked SIFT fails to produce robot
correspondence**。判定と下記の確認は、いずれもスクリプトが自動で出力する
（`report.json` の `outcome` と `mask_handling_sanity_check`）。

| 項目 | 値 |
|---|---|
| 列挙したペア | 256（front 16 × back 16、各1回） |
| マスク内 SIFT keypoint | front 192 / back 534（マスクなしでは 11,576 / 12,985） |
| keypoint 0 のビュー | front `frame_000036…`、`frame_000122…` |
| raw KNN query 合計 | 3,072 |
| mutual ratio match 合計 | 39（1ペアあたり最大 2） |
| F 推定対象（mutual ≥ 8） | 0 ペア（256 ペアすべて `fewer_than_8_mutual_matches`） |
| verified F group | 0 |
| bilateral / 局所安定 bilateral mapping | 0 / 0 |
| object-membership audit | 対象 0 件のため不要 |

マスク処理の確認: マスクなしで検出した keypoint のうち、中心が effective mask 内に
あるものは front 192 / back 534 で、マスク付き検出の件数と全 32 ビューで一致した。
したがってマスク処理の不具合ではない。ただし、これはこのマスク条件下で
マスク内の SIFT 特徴が少ないことを示すだけで、原因までは特定していない。

### 結果の解釈範囲

- 測定: 上表。マスク内の keypoint はマスクなし全体の 1.7%（front）/ 4.1%（back）。
  front-01..09 と front-16 はマスクが小さく断片的で、7×7 erosion 後の keypoint は
  0〜21 個しかない。erosion によって失われるマスク前景は、側ごとの合計で front 43.6% / back 45.6%、
  ビューごとでは 28.6〜76.2%。
- 交絡: 承認マスクは revision-006 の色ホワイトリスト（プレートの橙と、モーター・ハブの
  黄だけを残す）を経ている。黒いモーター部品、ネジ、エンコーダー、キャスター、
  ブラケットなど、剛体でも上記以外の色の部品は意図的に除外されている。
  したがって、この結果は「revision-007 マスクと固定 erosion の条件では SIFT 対応が
  得られなかった」ことを示すもので、ロボット領域の SIFT 全般が使えないとは示していない。
- 仮説（未検証）: 294×518 の処理画像では、マスクに残るプレート面のテクスチャが乏しい。
  加えて、front（ロボット正立）と back（反転）では、同じ表面がほとんど共視されない。
- 推奨（次の提案のみ。本 Issue では実行しない）: 事前の規則に従い、明示的な
  剛体ロボット landmark annotation。

## マスク

承認マスクは `results/mapanything/robot-mask-annotation-v1/revision-007/`（git 管理外）。
freeze content SHA-256 は
`36173ab57efeccf32ced6bfc845edaa56a2fb1b81a296f30aacacc3cc0c1e421`、
freeze file SHA-256 は
`32e4d8366c5b1ac10859ca8f865e4c44da9e4f20f82628a30548f6d8efd1d495`。
いずれもスクリプトに定数で固定し、一致しなければ停止する（fail closed）。

経緯（revision-001..006 は freeze 後に変更していない）:

- revision-001..003: 人手の画素アノテーション。revision-003 までに、ハブなどの
  追加修正（画素の追加を含む）を行った。revision-003 は 3 名のレビューで不承認。
- revision-004: 合意のとれたハブ／リムの補正（画素の追加）と、back 側の平らなテープの
  自動削除。電池ボックスのテープについて 3 名一致のブロッキングで不承認。
- revision-005: オーナーの依頼による AI 修正 2 サイクル（テープで固定された電池ボックスと
  テープの除去。削除のみ）。配線について 3 名一致のブロッキングで不承認。
- revision-006: 色ホワイトリスト（削除のみ）。3 名とも ACCEPT だったが、客観的な
  MINOR 違反（細い配線）が 1 件あり、規則に従って不承認。
- revision-007: 上記の配線だけを 1 回補正（back-09..16、削除のみ）。3 名とも ACCEPT で、
  客観的違反なし。承認。

Issue の手順からの逸脱（明記）:

- Issue が認めるマスク生成経路は「人手の画素アノテーション」または「固定した SAM」。
  revision-004..007 の削除は、オーナーが承認した AI 支援の決定的処理
  （ROI と色・形状の cue、色ホワイトリスト、細線除去）で、どちらの経路にも当たらない。
  その生成コードと記録は git 管理外の
  `results/mapanything/robot-mask-annotation-v1/revision-00{4..7}/` にあり、
  このリポジトリだけではマスクを再生成できない。リポジトリで固定しているのは
  マスクのハッシュである。
- マスクの独立レビュー（各回 3 名）は、読み取り専用の AI レビュアー（Claude サブエージェント）が行った。
  人による承認は、レビュー判定の運用（最小の追加補正、規則を緩めないこと）に対する
  オーナーの指示として行われた。
- マスクの承認（09:15 UTC）は matching の実行（約 09:17 UTC）より前で、
  matching の出力を見てマスクを調整してはいない。

effective mask は、承認マスクに `cv2.erode`（7×7 all-ones、1 回、OpenCV の既定の
境界処理）を適用して生成した。32 枚すべてで effective ⊆ accepted を確認した。
既定の境界処理では画像の外側を最大値とみなすため、画像の縁に接するマスクは縁の側から
3 px 削られない（9 ビュー、ビューごとの差は 17〜402 px）。この帯の中の keypoint は
SIFT 自体の縁除外により 0 件で、結果には影響しない。事前に固定した条件なので、
結果を見た後に変更はしていない。

## 固定条件

#108/#110 と同一: OpenCV 4.10.0（CPU、1 thread）、SIFT（nfeatures=0,
nOctaveLayers=3, contrastThreshold=0.04, edgeThreshold=10, sigma=1.6）、
BFMatcher L2 k=2、Lowe ratio 0.75 を双方向に適用して相互一致だけを採用、
mutual ≥ 8 のとき USAC_MAGSAC（1.0 px, 0.999, 10000）、F inlier ≥ 8 を verified とする。
ペアごとの seed も #108 と同一。変えたのは SIFT 検出時のマスクだけである。
#110 の深度考慮マッピングと #112 の重複判定は同じ関数を再利用したが、
対象の match が 0 件だったため実行されていない。

## 再現

リポジトリのルートで実行する（出力先は既存でない新しいディレクトリ）:

```bash
/home/mtake/.venvs/mapanything-1.1.4-gpu/bin/python \
  scripts/mapanything_robot_mask_correspondence.py \
  --output-dir results/mapanything/robot-mask-correspondence-v1/<new-run>
```

最終版のスクリプトで `run-v2` に再実行し、初回 `run-v1` と比べて precommit、matching
evidence、analysis、depth-mapping records、effective mask がバイト単位で同一であることを確認した。
`report.json` は run-v2 で判定と確認結果が追加されている。
要約は `configs/mapanything-robot-mask-correspondence-v1.json`。

## 実施していないこと

Sim(3)、3D RANSAC、Umeyama、ICP、候補の位置合わせ、物理計測、MapAnything 推論は
行っていない。raw Capture B の SQLite には、既存 helper による改ざん検知のための
バイト単位のハッシュ読み取りだけを行い、クエリは発行していない。
