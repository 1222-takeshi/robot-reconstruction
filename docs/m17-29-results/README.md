# M17-29 render_views.py のMac実走（base、2026-12-21）

Mac（MacBook Pro）の Blender 4.2.9 LTS で `scripts/m17_compare/render_views.py` を base バリアントで実走し、`docs/m17-28-results/`（R38）で整理した受入条件案5項目と照合した記録。前段の selection 生成は R35 と同じ手順で Mac system python3 により実生成したものを使った。後段（`photo_mask.py`・`compare.py`）の IoU 照合は含まない。モデル・評価定義の変更は含まない。

## 実行方法

```bash
/usr/bin/python3 scripts/m17_compare/list_frames.py \
  --package capture-data/b4a417d5-b249-44e9-9ae6-8ed232281ff7.rrcapture \
  --repo-root . --select 3 --out /tmp/selection-mac.json

~/Applications/Blender.app/Contents/MacOS/Blender \
  --background --python-exit-code 1 \
  --python scripts/m17_compare/render_views.py -- \
  --selection /tmp/selection-mac.json \
  --base-script scripts/m17_model/build_robot_base.py \
  --out-dir /tmp/m17-render-mac \
  --model-variant base
```

- selection JSON の SHA-256 は `b1b21d79aaa72e07…` で、R35 の Mac 実生成物と同一だった
- 出力はリポジトリ外（`/tmp`）へ生成し、リポジトリ内のファイルは一切変更していない
- 起動形は R38 の最小構成どおりで、ラッパー（`run_cycle.sh`）・環境変数・追加の環境用意は使っていない

## 受入条件案5項目との照合

| # | 条件案 | 結果 |
| --- | --- | --- |
| 1 | 終了コード0、`RENDER_VIEWS_DONE variant=base views=3` | 一致。終了コード0で同文字列が出力された |
| 2 | 選択3フレーム×2種の PNG と `bbox.json`・`render_log.json` | 一致。`frame_000120/000065/000093` の `_render_all.png` と `_render_id.png`、両 JSON が生成された |
| 3 | PNG の寸法が 256 × 192 | 一致。6ファイル全て 256 × 192 |
| 4 | `bbox.json` の範囲が全体 bounds と一致 | 一致（下記の注記あり）。実測 min (−0.07815, −0.07590, −0.03360) m、max (0.12815, 0.07590, 0.03360) m |
| 5 | `render_log.json` に3フレーム分の `lens_mm`・`shift_x`・`shift_y`・`pixel_aspect_y`・`scaled_intrinsics` | 一致。3フレーム分全て記録された（`frame_index` 120・65・93） |

注記（条件案4の前提の訂正）: R38 の条件案は全体 bounds を X −103.15…103.15 mm と対称形で書いていたが、これはプレートが車軸中心に対称という前提で、記録済みの形状とは異なる。実際の全体 bounds は、記録済みの抽出値（両端ギャップ 44.55/94.55 mm とタイヤ半径 33.6 mm）および `docs/m17-21-results/`・`docs/m17-fitcheck/session-guide.md` の記録どおり X −78.15…128.15 mm であり、今回の `bbox.json` はこれと一致した。条件案の数値の書き方が実形状に合っていなかったもので、モデル・評価定義の変更ではない。

## 版差をまたぐ一致（参考）

- `bbox.json` の SHA-256 は `4a75fdf4a225ade9…` で、`docs/m17-08-results/` に記録された DGX（Blender 4.0.2）実行時の `bbox.json` のハッシュと**バイト単位で完全一致**した
- PNG のバイトは版差で異なる前提のため照合対象にしていない（画素・IoU の照合は後段を含む別単位）

## 未充足・残作業

- 後段（写真マスク＋比較、IoU）まで通すサイクル全体の Mac 実走には、ホスト Python 環境（numpy・Pillow）の用意が引き続き要る（環境変更のため本単位の対象外）
- full バリアントの render_views Mac 実走は未実施
- 版差をまたぐレンダリング画素・IoU の再現性は未確認のまま
