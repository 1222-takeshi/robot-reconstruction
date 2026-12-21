# M17-32 render_views.py のMac実走（full、2026-12-21）

Mac（MacBook Pro）の Blender 4.2.9 LTS で `scripts/m17_compare/render_views.py` を full バリアントで実走し、`docs/m17-28-results/`（R38）で整理した受入条件案5項目（variant を full に読み替えたもの）と照合した記録。R39（base 実走）の後続。前段の selection 生成は R35・R39 と同じ手順で Mac system python3 により実生成したものを使った。後段（`photo_mask.py`・`compare.py`）の IoU 照合は含まない。モデル・評価定義の変更は含まない。

## 実行方法

```bash
/usr/bin/python3 scripts/m17_compare/list_frames.py \
  --package capture-data/b4a417d5-b249-44e9-9ae6-8ed232281ff7.rrcapture \
  --repo-root . --select 3 --out /tmp/selection-mac-full.json

~/Applications/Blender.app/Contents/MacOS/Blender \
  --background --python-exit-code 1 \
  --python scripts/m17_compare/render_views.py -- \
  --selection /tmp/selection-mac-full.json \
  --base-script scripts/m17_model/build_robot_base.py \
  --top-script scripts/m17_model/build_robot_top.py \
  --out-dir /tmp/m17-render-mac-full \
  --model-variant full
```

- selection JSON の SHA-256 は `b1b21d79aaa72e07…` で、R35・R39 の Mac 実生成物と同一だった
- 出力はリポジトリ外（`/tmp`）へ生成し、リポジトリ内のファイルは一切変更していない
- 起動形は R38 の最小構成どおりで、ラッパー（`run_cycle.sh`）・環境変数・追加の環境用意は使っていない

## 受入条件案5項目との照合

| # | 条件案 | 結果 |
| --- | --- | --- |
| 1 | 終了コード0、`RENDER_VIEWS_DONE variant=full views=3` | 一致。終了コード0で同文字列が出力された |
| 2 | 選択3フレーム×2種の PNG と `bbox.json`・`render_log.json` | 一致。`frame_000120/000065/000093` の `_render_all.png` と `_render_id.png`、両 JSON が生成された |
| 3 | PNG の寸法が 256 × 192 | 一致。6ファイル全て 256 × 192 |
| 4 | `bbox.json` の範囲が全体 bounds と一致 | 一致。実測 min (−0.07815, −0.07590, −0.03360) m、max (0.12815, 0.07590, 0.03970) m |
| 5 | `render_log.json` に3フレーム分の `lens_mm`・`shift_x`・`shift_y`・`pixel_aspect_y`・`scaled_intrinsics` | 一致。3フレーム分全て記録され、`model_variant` は全て `full` |

条件案4の全体 bounds は、X・Y が base（R39）と同一で、Z の最大だけが装備側の記録値に置き換わった形である。Z 最大 39.7 mm は `docs/m17-05-results/` および R30（`docs/m17-21-results/`）に記録された BatteryBox の上面（Z 13.2…39.7 mm）と一致し、X・Y の範囲は装備6点のいずれも base の全体 bounds の内側にある（R30 の bounds 記録による）ため、full でも X・Y は変わらない。

## 参考値

- `bbox.json` の SHA-256 は `8857c775e0885145…`。full バリアントの `bbox.json` については DGX 実行時のハッシュ記録がリポジトリ内にないため、バイト単位の版差照合は行っていない（base では R39 で DGX 4.0.2 記録とバイト一致を確認済み）
- PNG のバイトは版差で異なる前提のため照合対象にしていない（画素・IoU の照合は後段を含む別単位）

## 未充足・残作業

- 後段（写真マスク＋比較、IoU）まで通すサイクル全体の Mac 実走には、ホスト Python 環境（numpy・Pillow）の用意が引き続き要る（環境変更のため本単位の対象外）。後段の前提棚卸しは M17-33 で別途行う
- 版差をまたぐレンダリング画素・IoU の再現性は未確認のまま
- これで render_views.py の Mac 実走は base・full の両バリアントとも完了した
