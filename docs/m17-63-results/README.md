# M17-63 render_views base の bbox 自己再現確認（2026-12-22）

R39（`docs/m17-29-results/`）の Mac 実走（base バリアント）について、同一手順を Mac でもう1回実行し、生成物が R39 の生成物と一致するかを確認した記録。R71（`docs/m17-61-results/`）の full 版に対応する base 版であり、base の `bbox.json` は DGX（Blender 4.0.2）実行時の記録ハッシュともバイト一致が確認済みのため、Mac 内での自己再現と合わせて記録する。モデル・評価定義の変更は含まない。

## 実行方法

R39 と同一の手順・起動形（Mac Blender 4.2.9 LTS、Blender バイナリ直接指し）で実行した。

```bash
/usr/bin/python3 scripts/m17_compare/list_frames.py \
  --package capture-data/b4a417d5-b249-44e9-9ae6-8ed232281ff7.rrcapture \
  --repo-root . --select 3 --out /tmp/selection-mac-base-r73.json

~/Applications/Blender.app/Contents/MacOS/Blender \
  --background --python-exit-code 1 \
  --python scripts/m17_compare/render_views.py -- \
  --selection /tmp/selection-mac-base-r73.json \
  --base-script scripts/m17_model/build_robot_base.py \
  --out-dir /tmp/m17-render-mac-base-r73 \
  --model-variant base
```

- 照合先の R39 生成物は、R39 実行時の出力ディレクトリ（リポジトリ外 `/tmp/m17-render-mac`）に残っていた実物ファイルそのもの
- 今回の出力もリポジトリ外へ生成し、リポジトリ内のファイルは一切変更していない

## 結果

- 終了コード0、`RENDER_VIEWS_DONE variant=base views=3` が出力された
- selection JSON の SHA-256 は `b1b21d79aaa72e07…` で、R35・R39・R42・R71 の Mac 実生成物と同一だった
- **`bbox.json` は R39 の生成物とバイト単位で完全一致した**（SHA-256 `4a75fdf4a225ade96f216a4cfbdaee55e703fd4940cb39b36f102b41755eb6f9`、173 バイト）。このハッシュは `docs/m17-08-results/` に記録された DGX（Blender 4.0.2）実行時の `bbox.json` のハッシュとも同一であり、Mac 自己再現と版差をまたぐ一致の両方が改めて確認できた。範囲は min (−0.07815, −0.07590, −0.03360) m、max (0.12815, 0.07590, 0.03360) m で、R39 の記録値とも一致する
- `render_log.json` もバイト単位で完全一致した（SHA-256 `5597f3feba8842b6…`、963 バイト）
- PNG 6点はファイルサイズが R39 の生成物と全て同一だったが、バイトは6点とも一致しなかった（R71 の full でも同じ結果。画素・IoU の照合は後段を含む別単位の対象であり、本記録では切り分けまでとしない）

| ファイル | バイト数（R39＝今回） | バイト照合 |
| --- | --- | --- |
| bbox.json | 173 | 一致 |
| render_log.json | 963 | 一致 |
| frame_000120_render_all.png | 26,486 | 不一致（サイズのみ一致） |
| frame_000120_render_id.png | 2,581 | 不一致（サイズのみ一致） |
| frame_000065_render_all.png | 26,498 | 不一致（サイズのみ一致） |
| frame_000065_render_id.png | 2,580 | 不一致（サイズのみ一致） |
| frame_000093_render_all.png | 26,306 | 不一致（サイズのみ一致） |
| frame_000093_render_id.png | 2,401 | 不一致（サイズのみ一致） |

- これで render_views の bbox 自己再現確認は base・full の両バリアントで完了した（full は R71）

## 未充足・残作業

- PNG のバイト差の内訳（画素が同一か否か）は未確認。比較サイクル全体としては R58〜R63 で IoU・comparison.json の一致が確認済みであり、本記録の PNG バイト差はそれと矛盾しない
- DGX Blender 4.0.2 での確認が要る残件（`wm.stl_export`／フォールバック分岐）は DGX 解禁待ちのまま
