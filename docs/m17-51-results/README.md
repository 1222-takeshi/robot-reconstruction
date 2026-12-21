# M17-51 STL旧オペレーター移行の実施（2026-12-22）

R33 の読み替えに基づき、維持スクリプト4件の STL 旧オペレーター `bpy.ops.export_mesh.stl` を現行オペレーター `bpy.ops.wm.stl_export` へ機械的に移行し、Mac Blender 4.2.9 で `main()` 全体の実走と記録値との照合を行った記録。寸法値・評価定義の変更は含まない。

## 移行内容

| ファイル | 変更 |
| --- | --- |
| `scripts/m17_model/build_robot_base.py` | `export_mesh.stl(axis_forward, axis_up)` → `wm.stl_export(forward_axis, up_axis)`（`filepath`・`global_scale` は同名） |
| `scripts/m17_model/build_robot_base_v2.py` | 同上 |
| `scripts/m17_model/build_robot_top.py` | 同上 |
| `scripts/m17_model/build_mount_example.py` | 同上 |

対象外とした2件（R33 の使用箇所の残り）:

- `scripts/m17_poc/build_model.py`: PoC 最良ランの保管コードであり、記録としての性質を変えないため移行しない。ライブラリ経路は従来どおり動作する（R37）
- `scripts/m17_blender_plate.py`: 既に現行オペレーター優先の分岐になっており、旧オペレーターは実行されないフォールバック側のみのため移行しない

## 実走結果（Mac Blender 4.2.9 LTS、`--background --python-exit-code 1`）

- 4スクリプトとも `main()` 全体が終了コード0で完走し、STL・OBJ・MTL・レンダリングPNGが全て生成された
- `build_robot_base.py`: EXTRACTED_JSON の11値が記録値と全て完全一致（両端ギャップ 44.55/94.55 を含む）。移行前コードへ R28 と同じ一時読み替えを適用した実行と移行後の実行で、生成 STL がバイト単位で一致した
- `build_robot_base_v2.py`: EXTRACTED_JSON の11値が全て完全一致。STL から算出した総体積 168,541.5 mm³ が記録された部品別体積の合計（プレート 62,945.4＋タイヤ 51,104.5×2＋車軸 3,387.1）と一致
- `build_robot_top.py`: EQUIPMENT_JSON の装備6点の bounds が R30 の記録値と全て完全一致し、FIT は全項目 true、干渉は許可済みの車軸―モーター2組のみ
- `build_mount_example.py`: bounds (46.0, −45.0, 13.2)〜(86.0, 45.0, 62.2)（外形 40.0 × 90.0 × 49.0 mm）・体積 22,928.0 mm³・非多様体辺 0・連結成分数 1 が記録値と全て完全一致

## 既知の影響（STL バイト）

- 移行後の STL バイトは、従来記録（DGX Blender 4.0.2＋旧オペレーターで再生成しバイト一致を確認した記録）のハッシュとは一致しない。書き出し実装の差によるもので、サイズは一致し、寸法抽出値・体積への影響はない（R33 で整理済み）
- 参考: Mac 4.2.9＋現行オペレーターでの base の model.stl は 272,284 バイト、SHA-256 `5ec8bac81e92fe10f05ee9a6ca236fed06d744ffcfea368490c49335de67a277`
- OBJ／MTL は STL オペレーターの変更自体では変わらない（版差によるバイト差は R28 の記録どおり）
- DGX Blender 4.0.2 側で `wm.stl_export` が使えるかは版履歴からの推定に留まる（DGX は本人の指示で DeepSeek 専用につき接続して確認していない）。旧オペレーターが残る環境でも本変更は現行オペレーターのみを使うため、4.0.2 での動作は DGX が使える状態になった時点のスモークで確認する
