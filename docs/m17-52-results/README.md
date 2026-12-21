# M17-52 Mac実走値と横断比較表の照合追補（2026-12-22）

`docs/m17-15-results/` の横断比較表の数値が、Mac 実走（R58・R59・R60）で得た comparison.json の値と矛盾しないかを読み取り専用で機械照合した追補記録。横断比較表の数値そのものは変更していない。新しい値や判定は入れていない。

## 照合方法

- 照合先: Mac 実走の comparison.json（`~/m17compare-runs/all-variants-run2/`、R60 の2回目実走分。1回目・2回目ともバイト一致を確認済みで、SHA-256 は base `cb3d84ba5a0257b94a063b69586e9bc0562bc98afc5a876f558c392865816114`、full `b84c75a71cc588e3d659fc46c59e028caf538ce9f3f6644bec367186b416c0c1`）
- この2つのハッシュは、横断比較表の出典として M17-15 自身が掲げる M17-12・M17-13 の comparison.json のハッシュと同一である。つまり Mac 実走は DGX 記録とバイト単位で同じ comparison.json を再現しており、表の出典値と Mac 実走値は同一の値である
- 横断比較表の全体表6行（IoU・judged IoU・Photo px・Render px・有効深度なし Render px の30セル）と部品別表30行の数値セルを、comparison.json の対応フィールド（`iou`・`iou_judged`・`photo_px`・`render_px`・`render_unknown_depth_px`、部品別は `visible_render_px`・`coverage`・`render_only_px`・`render_only_share`）と機械的に突合した。full のみに存在する装備部品の base 側 `-` セルは、base 側に当該部品が存在しないことの確認として照合した

## 照合結果

- 数値セルの照合は198件、不一致は0件
- 特に、従来は frame 120 のみ記録値が知られていた full の judged IoU は、Mac 実走で3フレーム分（0.7919 / 0.9239 / 0.9084）が得られ、横断比較表の記載と全て一致した
- 横断比較表の本文の記述（BasePlate が両バリアント全フレームで最大の render-only 寄与、BatteryBox が full の全フレームで第2位、全体 IoU の full vs base の大小関係、遠側タイヤの観測限界、Axle が全フレーム不可視）も、Mac 実走値と矛盾しない

## 結論

- 横断比較表は Mac 実走値と完全に整合しており、追補すべき差異はない
- 過去サイクルの実物 comparison.json 再検証（DGX 保管分）は従来どおり保留で、本記録の Mac 実走分とは別である
