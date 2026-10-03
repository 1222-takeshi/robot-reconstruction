# M6: robot-only マスクによる front/back 対応点取得評価（#116）

#114 では、#112 の最終変換を支持した対応のうち 74/83（89.16%）が
BACKGROUND_BACKGROUND で、ROBOT_ROBOT は 92 件中 2 件だった。#116 は、
特徴検出をレビュー済みのロボットマスク内に限定したとき、ロボット固有の
cross-capture 対応が得られるかを測定した。Sim(3)・3D 位置合わせは行っていない。

## 結果（Outcome C）

事前に固定した判定基準により **Outcome C — masked SIFT fails to produce robot
correspondence**。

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
| object-membership audit | 対象 0 件のため未実施 |

検証: マスクなしで検出した keypoint のうち中心が effective mask 内にある数は
front 192 / back 534 で、マスク付き検出の数と完全に一致した。マスク処理の
不具合ではなく、ロボット領域内の SIFT 特徴が少ないことによる結果である。

### 観察・測定・仮説の区別

- 測定: 上表。ロボット領域内の keypoint はマスクなし全体の 1.7%（front）/
  4.1%（back）。front 側の多くのビュー（front-01..09, 16）はマスクが小さく
  断片的で、7×7 erosion 後に keypoint が 0〜21 個しか残らない。
- 仮説（未検証）: 294×518 の処理画像ではロボットのプレート・モーター面の
  テクスチャが乏しく、front（ロボット正立）と back（反転）でロボットの
  同一表面がほとんど共視されないため、SIFT の ratio test を通る対応が
  成立しにくい。
- 推奨（次の提案のみ、本 Issue では実行しない）: 明示的な剛体ロボット
  landmark annotation。

## マスク

最終的に承認したマスクは
`results/mapanything/robot-mask-annotation-v1/revision-007/`（git 管理外）。
freeze content SHA-256:
`36173ab57efeccf32ced6bfc845edaa56a2fb1b81a296f30aacacc3cc0c1e421`。

経緯（各 revision は前の revision からの削除のみ。revision-001..006 は不変）:

- revision-003: 人手アノテーション。3 名レビューで不承認。
- revision-004: 合意のとれたハブ／リムの補正と、back 側の平らなテープの自動削除。
  電池ボックスのテープについて 3 名一致のブロッキングで不承認。
- revision-005: オーナーの依頼による AI 修正 2 サイクル（テープで固定された
  電池ボックス、テープの除去）。配線について 3 名一致のブロッキングで不承認。
- revision-006: 色ホワイトリスト（プレートの橙／モーター・ハブの黄のみ残す）。
  3 名とも ACCEPT だが、客観的な MINOR 違反（細い配線）が 1 件あり、規則どおり不承認。
- revision-007: 上記の配線だけを 1 回、削除のみで補正（back-09..16）。
  3 名とも ACCEPT、客観的違反なし。承認。

effective mask は承認マスクに `cv2.erode`（7×7 all-ones、1 回）を適用して
生成し、32 枚すべてで effective ⊆ accepted を確認した。

## 固定条件

#108/#110 と同一: OpenCV 4.10.0（CPU、1 thread）、SIFT（nfeatures=0,
nOctaveLayers=3, contrastThreshold=0.04, edgeThreshold=10, sigma=1.6）、
BFMatcher L2 k=2、Lowe ratio 0.75 を双方向に適用し相互一致のみ採用、mutual ≥ 8 で USAC_MAGSAC
（1.0 px, 0.999, 10000）、F inlier ≥ 8 を verified とする。ペアごとの seed は #108 と同一。
変えたのは SIFT 検出時のマスクだけである。#110 の深度考慮マッピングと
#112 の重複判定は同じ関数を再利用したが、対象の match が 0 件だったため実行されていない。

## 再現

```bash
/home/mtake/.venvs/mapanything-1.1.4-gpu/bin/python \
  scripts/mapanything_robot_mask_correspondence.py \
  --output-dir results/mapanything/robot-mask-correspondence-v1/<new-run>
```

整形後のスクリプトで別ディレクトリに再実行し、precommit・matching
evidence・analysis・report・effective mask がすべてバイト単位で同一であることを確認した。
要約は `configs/mapanything-robot-mask-correspondence-v1.json`。

## 実施していないこと

Sim(3)、3D RANSAC、Umeyama、ICP、候補の位置合わせ、物理計測、MapAnything 推論、
raw Capture A/B SQLite へのアクセスは行っていない。
