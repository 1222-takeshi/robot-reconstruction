# M17-19 Mac Blenderでのモデル生成スモーク（2026-12-21）

Mac（MacBook Pro）の Blender 4.2.9 LTS で維持モデルスクリプト `scripts/m17_model/build_robot_base.py` をヘッドレス実行し、生成と寸法抽出が従来記録（DGX Blender 4.0.2、`docs/m17-04-results/` および `docs/m17-repro-222-results/`）と一致するか一次確認した記録。モデル・評価定義の変更は含まない。比較サイクル実走・IoU判定は対象外。

## そのまま実行した結果（未充足）

維持スクリプトを無変更で実行すると、STL書き出しで失敗し終了コード1となった。

- OBJ書き出し（`bpy.ops.wm.obj_export`）は成功し、`OBJ_CHECK` は overall width 151.8 mm・タイヤ中心 ±63.6 mm を出力した
- STL書き出しの `bpy.ops.export_mesh.stl` が Blender 4.2 では削除されており `AttributeError` で停止した。このため `model.stl`・レンダリングPNG・`EXTRACTED_JSON` は出力されなかった
- 同じ旧オペレーターは `build_robot_base_v2.py`・`build_robot_top.py`・`build_mount_example.py`・`scripts/m17_poc/build_model.py` でも使われている（読み取り確認のみ。本記録では変更しない）

## 1行だけ差し替えたコピーでの実行（参考）

寸法抽出までを確認するため、リポジトリ外（作業用一時コピー）でSTL書き出しの1行だけを現行オペレーター `bpy.ops.wm.stl_export`（引数は `forward_axis` / `up_axis` へ読み替え）に差し替えて実行した。形状生成・寸法抽出のコードは無変更で、維持スクリプト自体も変更していない。

- 終了コード0。`model.stl` / `model.obj` / `model.mtl` と3視点PNGが全て生成された
- `EXTRACTED_JSON` の11値は従来記録（`docs/m17-04-results/` の抽出値）と全て完全一致した（差0.0）。うち end gap 2件が基準値比 +0.25 mm なのは従来記録どおりの閉合差配分である

| Dimension | Recorded (DGX, 4.0.2) | Mac (4.2.9 LTS) | Diff |
| --- | ---: | ---: | ---: |
| tire_diameter_mm | 67.2 | 67.2 | 0.0 |
| tire_width_mm | 24.6 | 24.6 | 0.0 |
| overall_width_mm | 151.8 | 151.8 | 0.0 |
| plate_width_mm | 99.3 | 99.3 | 0.0 |
| plate_length_mm | 206.3 | 206.3 | 0.0 |
| plate_end_to_tire_rear_mm | 44.55 | 44.55 | 0.0 |
| plate_end_to_tire_front_mm | 94.55 | 94.55 | 0.0 |
| hub_face_spacing_mm | 151.0 | 151.0 | 0.0 |
| hub_diameter_mm | 52.0 | 52.0 | 0.0 |
| plate_top_above_axle_mm | 13.2 | 13.2 | 0.0 |
| tire_centre_spacing_mm | 127.2 | 127.2 | 0.0 |

## ファイルのバイト一致（参考・判定なし）

| File | DGX record (bytes / sha256) | Mac (bytes / sha256) | Note |
| --- | --- | --- | --- |
| model.stl | 272284 / `8d2b6c47ba0783f3…` | 272284 / `5ec8bac81e92fe10…` | サイズ一致、バイトは相違（書き出し実装の版差） |
| model.obj | 204437 / `519229bfba3c6101…` | 204441 / `c33ebe8a4f21317f…` | +4バイト（版数コメント行の差） |
| model.mtl | 785 / `e57ec3c300cebab3…` | 789 / `96d2369507ba73b4…` | +4バイト（同上） |

OBJは無変更実行分と差し替えコピー実行分で同一ハッシュとなり、Mac側では決定的だった。PNGは版差でバイトが異なる（画素の照合は本スモークの対象外）。

## 未充足・残作業

- 維持スクリプトのままではMac Blender 4.2.9 でSTL書き出しができない。現行オペレーターへの移行はモデルスクリプトの変更になるため、本スモークでは行わず残作業として記録するに留める
- 版差をまたぐレンダリング比較（IoU）の再現性は未確認のまま（R25記録どおり）。実走には比較側のPython環境（numpy・Pillow）が別途要る
