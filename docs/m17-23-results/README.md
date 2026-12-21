# M17-23 STL旧オペレーター移行の影響棚卸し（2026-12-21）

Blender 4.2 で削除された旧STL書き出しオペレーター `bpy.ops.export_mesh.stl` の使用箇所6ファイルを読み取り専用で洗い出し、現行オペレーター `bpy.ops.wm.stl_export` への引数読み替えと、移行した場合の影響を整理した記録。R28（`docs/m17-19-results/`）・R30（`docs/m17-21-results/`）の残作業への対応である。移行の実施は維持スクリプトの変更になるため本棚卸しには含めず、スクリプトは一切変更していない。新しい値や判定は入れていない。

## 使用箇所

| # | ファイル | 行 | 呼び出しの引数 | 備考 |
| --- | --- | ---: | --- | --- |
| 1 | `scripts/m17_model/build_robot_base.py` | 389 | `filepath`, `axis_forward="Y"`, `axis_up="Z"`, `global_scale=1.0` | 維持モデル（base）の `main()` |
| 2 | `scripts/m17_model/build_robot_base_v2.py` | 512 | 同上 | 変種スクリプトの `main()` |
| 3 | `scripts/m17_model/build_robot_top.py` | 455 | 同上（出力は `model_top.stl`） | 維持モデル（full）の `main()` |
| 4 | `scripts/m17_model/build_mount_example.py` | 390 | 同上（出力は `mount.stl`） | マウント例の `main()` |
| 5 | `scripts/m17_poc/build_model.py` | 324 | 同上 | PoC最良ラン（保管コード）の `main()` |
| 6 | `scripts/m17_blender_plate.py` | 83 | `filepath`, `use_selection=True` | 後述のとおり分岐のフォールバック側のみ |

6件中5件は引数が完全に同一のパターン（`axis_forward` / `axis_up` / `global_scale`）で、いずれも各スクリプトの `main()` 内の書き出し段にある。ライブラリ読み込みの経路（R29・R30で確認）では実行されない。

`scripts/m17_blender_plate.py` だけは形が違い、既に現行オペレーターを優先する分岐になっている。

```python
if "stl_export" in dir(bpy.ops.wm):
    stl_status = bpy.ops.wm.stl_export(
        filepath=str(stl_path), export_selected_objects=True)
else:
    stl_status = bpy.ops.export_mesh.stl(filepath=str(stl_path), use_selection=True)
```

旧オペレーターはフォールバック側にのみ残り、現行オペレーターが存在する環境（DGX 4.0.2・Mac 4.2.9 のいずれでも該当するはず）では実行されない死に分岐である。

## 引数の読み替え

Mac Blender 4.2.9 で `bpy.ops.wm.stl_export` のプロパティを実地に確認した。読み替えは次のとおりで、いずれも意味は変わらない。

| 旧 (`export_mesh.stl`) | 新 (`wm.stl_export`) | 備考 |
| --- | --- | --- |
| `filepath` | `filepath` | 同名 |
| `axis_forward="Y"` | `forward_axis="Y"` | 新側の既定値も `"Y"` |
| `axis_up="Z"` | `up_axis="Z"` | 新側の既定値も `"Z"` |
| `global_scale=1.0` | `global_scale=1.0` | 同名・既定値も 1.0 |
| `use_selection=True`（plate のみ） | `export_selected_objects=True` | plate は分岐側で既にこの形 |

モディファイア適用は旧側・新側とも既定で有効（新側 `apply_modifiers` の既定値 `True` を確認）で、読み替えで明示する必要はない。

Mac 4.2.9 での実地確認:

- `bpy.ops.export_mesh.stl(...)` の呼び出しは `AttributeError`（オペレーターが見つからない）で失敗する（R28記録と一致）
- 読み替え後の引数で `bpy.ops.wm.stl_export(filepath=..., forward_axis="Y", up_axis="Z", global_scale=1.0)` を呼ぶと `{'FINISHED'}` を返し、ファイルが書き出される

## 移行した場合の影響

### DGX Blender 4.0.2 側の互換

- `wm.stl_export` は Blender 3.3 で導入された現行のSTL書き出し実装であり、引数名（`forward_axis` / `up_axis` / `global_scale` / `export_selected_objects`）は 4.0.2 でも同じはずである。移行すれば同一コードが DGX 4.0.2 と Mac 4.2.9 の両方で動く形になる
- ただし DGX 実機での存在・引数の確認は行っていない（DGX は本人の指示で DeepSeek 専用につき接続しない）。根拠は Blender の版履歴と、plate スクリプトが現行オペレーター優先の分岐で DGX 4.0.2 上の検証（#185）を通っていることからの推定に留まる
- 旧オペレーターは 4.0.2 には存在するため、移行しなくても DGX 側は従来どおり動く。移行の動機は Mac 4.2.9 側で `main()` の書き出しまで通すことにある

### 再生成バイト一致の既存記録への影響

- 既存記録（`docs/m17-04-results/` ほか）は、DGX 4.0.2＋旧オペレーターでの再生成で STL／OBJ／MTL がバイト一致することを記録している
- R28 では、Mac 4.2.9＋現行オペレーターの書き出しで STL はサイズ一致・ハッシュ相違だった（書き出し実装の差）。寸法抽出の11値は完全一致しており、形状・寸法への影響はない
- したがって移行すると、STL のバイトは既存記録のハッシュと一致しなくなる。再生成バイト一致を記録し直す場合は、移行と同一の変更として扱い、旧記録とは別に版と書き出し実装を明記する必要がある
- OBJ／MTL は STL オペレーターの変更自体では変わらない（R28 の OBJ／MTL のバイト差は Blender の版数コメント行によるもので、オペレーターではなく版差が原因）。PNG レンダリングも無関係

## 未充足・残作業

- 移行の実施そのものは維持スクリプトの変更になるため、本棚卸しでは行っていない。実施する場合は上記のバイト一致記録の扱い（記録の取り直し）とセットで、別単位として扱う
- DGX 4.0.2 実機での `wm.stl_export` の確認は、DGX が使える状態になった時点で読み替え済みコードのスモークとして行うのがよい（現時点では接続しない）
