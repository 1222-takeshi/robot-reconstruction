# M17-59 m17_poc/build_model.py の一時読み替えでの main() 実走確認（2026-12-22）

PoC ラウンド2の最良ラン L1 として保管された生成コード `scripts/m17_poc/build_model.py` について、R37 で残作業とした `main()` 全体（STL／OBJ 書き出しとレンダリングまで）の Mac 実走を確認した記録。保管コードは移行しない原則（R61 の対象外記録）のまま、リポジトリ外の一時コピーで STL 書き出しの呼び出しだけを R33 の読み替え表どおり現行オペレーターへ読み替えて実行した。保管コード自体・モデル・評価定義の変更は含まない。

## 実行方法

- 一時コピーはリポジトリ外（`/tmp`）に作成し、リポジトリ内のファイルは一切変更していない
- 読み替え箇所は1か所のみ（`main()` 内の STL 書き出し、元は324〜325行目）:

```python
# 元（保管コード）
bpy.ops.export_mesh.stl(filepath=os.path.join(out, "model.stl"),
                        axis_forward="Y", axis_up="Z", global_scale=1.0)  # metres
# 読み替え後（一時コピーのみ）
bpy.ops.wm.stl_export(filepath=os.path.join(out, "model.stl"),
                      forward_axis="Y", up_axis="Z", global_scale=1.0)  # metres
```

- 起動形は Mac Blender 4.2.9 LTS の `--background --python-exit-code 1` で、引数は `--out-dir` のみ（既定寸法）。あわせて無変更のコピーも同じ形で実行した

## 結果

### 無変更コピー（対照）

- 終了コード1で失敗した。OBJ 書き出し（`bpy.ops.wm.obj_export`）までは成功し `model.obj`・`model.mtl` が生成されたが、STL 書き出しで `AttributeError: Calling operator "bpy.ops.export_mesh.stl" error, could not be found` となり、`model.stl`・レンダリング PNG・`EXTRACTED_JSON` は出力されなかった（R37 の見込みどおり）

### 読み替えコピー

- 終了コード0で完走し、生成物6点（`model.stl`・`model.obj`・`model.mtl`・3視点 PNG）が全て生成された
- `EXTRACTED_JSON` の11値は `docs/m17-07-results/` の記録値（L1 を含む全9ラン共通の値）と全て完全一致した（差0.0）。両端ギャップが基準値比 +0.25（44.55 / 94.55）なのは従来記録どおりの閉合差配分である

| 項目 | 記録値 | Mac 4.2.9（一時読み替え） |
| --- | ---: | ---: |
| tire_diameter_mm | 67.2 | 67.2 |
| tire_width_mm | 24.6 | 24.6 |
| overall_width_mm | 151.8 | 151.8 |
| plate_width_mm | 99.3 | 99.3 |
| plate_length_mm | 206.3 | 206.3 |
| plate_end_to_tire_rear_mm | 44.55 | 44.55 |
| plate_end_to_tire_front_mm | 94.55 | 94.55 |
| hub_face_spacing_mm | 151.0 | 151.0 |
| hub_diameter_mm | 52.0 | 52.0 |
| plate_top_above_axle_mm | 13.2 | 13.2 |
| tire_centre_spacing_mm | 127.2 | 127.2 |

- 生成物の参考値（バイト照合の対象ではない）: `model.stl` 270,084 バイト・SHA-256 `ed8022cb299cfdd0…`、`model.obj` 202,713 バイト・`6ed74ea2473ab405…`、`model.mtl` 789 バイト・`96d2369507ba73b4…`（`model.mtl` のハッシュは維持モデル側の Mac 記録と同一で、素材定義が共通のため）

## 未充足・残作業

- 保管コード自体の移行は行っていない（R61 の対象外判断のまま）。Mac で `main()` を通すには本記録の一時読み替えが引き続き要る
- DGX Blender 4.0.2 での `wm.stl_export` の動作確認は DGX 解禁待ち（R61・R65 の残置と同一件）
- 版差をまたぐレンダリング比較（IoU）の再現性は未確認のまま
