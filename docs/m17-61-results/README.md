# M17-61 render_views full の bbox 自己再現確認（2026-12-22）

R42（`docs/m17-32-results/`）の Mac 実走（full バリアント）について、同一手順を Mac でもう1回実行し、生成物が R42 の生成物と一致するかを確認した記録。full バリアントの `bbox.json` には DGX 実行時のハッシュ記録がリポジトリ内にないため、Mac 内での自己再現として記録する。モデル・評価定義の変更は含まない。

## 実行方法

R42 と同一の手順・起動形（Mac Blender 4.2.9 LTS、Blender バイナリ直接指し）で実行した。

```bash
/usr/bin/python3 scripts/m17_compare/list_frames.py \
  --package capture-data/b4a417d5-b249-44e9-9ae6-8ed232281ff7.rrcapture \
  --repo-root . --select 3 --out /tmp/selection-mac-full-r71.json

~/Applications/Blender.app/Contents/MacOS/Blender \
  --background --python-exit-code 1 \
  --python scripts/m17_compare/render_views.py -- \
  --selection /tmp/selection-mac-full-r71.json \
  --base-script scripts/m17_model/build_robot_base.py \
  --top-script scripts/m17_model/build_robot_top.py \
  --out-dir /tmp/m17-render-mac-full-r71 \
  --model-variant full
```

- 照合先の R42 生成物は、R42 実行時の出力ディレクトリ（リポジトリ外 `/tmp`）に残っていた実物ファイルそのもの
- 今回の出力もリポジトリ外へ生成し、リポジトリ内のファイルは一切変更していない

## 結果

- 終了コード0、`RENDER_VIEWS_DONE variant=full views=3` が出力された
- selection JSON の SHA-256 は `b1b21d79aaa72e07…` で、R35・R39・R42 の Mac 実生成物と同一だった
- **`bbox.json` は R42 の生成物とバイト単位で完全一致した**（SHA-256 `8857c775e08851456528d40dc748e491aa933186024f6ec8c94c73ed0d8b18c9`、173 バイト。R42 の記録にあった短縮ハッシュ `8857c775e0885145…` とも一致）。範囲は min (−0.07815, −0.07590, −0.03360) m、max (0.12815, 0.07590, 0.03970) m で、R42 の記録値とも一致する
- `render_log.json` もバイト単位で完全一致した（SHA-256 `4726ffa773e9588e…`、963 バイト）
- PNG 6点はファイルサイズが R42 の生成物と全て同一だったが、バイトは6点とも一致しなかった。画素・IoU の照合は後段を含む別単位の対象であり、本記録では切り分けまでとしない（M17-54 でも PNG のバイト一致は将来の保証ではないと明記している）

| ファイル | バイト数（R42＝今回） | バイト照合 |
| --- | --- | --- |
| bbox.json | 173 | 一致 |
| render_log.json | 963 | 一致 |
| frame_000120_render_all.png | 26,481 | 不一致（サイズのみ一致） |
| frame_000120_render_id.png | 2,837 | 不一致（サイズのみ一致） |
| frame_000065_render_all.png | 26,458 | 不一致（サイズのみ一致） |
| frame_000065_render_id.png | 2,904 | 不一致（サイズのみ一致） |
| frame_000093_render_all.png | 26,296 | 不一致（サイズのみ一致） |
| frame_000093_render_id.png | 2,607 | 不一致（サイズのみ一致） |

## 未充足・残作業

- full の `bbox.json` についても DGX 側のハッシュ記録は引き続きなく、版差をまたぐ照合は行っていない（base では R39 で DGX 4.0.2 記録とバイト一致を確認済み）
- PNG のバイト差の内訳（画素が同一か否か）は未確認。比較サイクル全体としては R58〜R63 で IoU・comparison.json の一致が確認済みであり、本記録の PNG バイト差はそれと矛盾しない
