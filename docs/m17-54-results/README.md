# M17-54 Mac 4.2.9＋現行オペレーターでの再生成バイト一致の記録取り直し（2026-12-22）

R61 の移行後スクリプトについて、新しい書き出し条件（Mac Blender 4.2.9 LTS＋現行オペレーター `bpy.ops.wm.stl_export`）での再生成バイト一致を、旧記録（DGX Blender 4.0.2＋旧オペレーター）とは別記録として取り直した記録。スクリプト・値・評価定義の変更は含まない。

## 書き出し条件（明記）

- Blender: Mac Blender 4.2.9 LTS（`~/Applications/Blender.app`）
- STL 書き出し: `bpy.ops.wm.stl_export`（R61 移行後の現行オペレーター）
- OBJ 書き出し: `bpy.ops.wm.obj_export`
- 対象: `scripts/m17_model/build_robot_base.py` の `main()` 全体（`--background --python-exit-code 1`、引数は `--out-dir` のみで既定寸法）
- 出力はリポジトリ外（`~/m17-r64/run1/`・`~/m17-r64/run2/`）へ2回分けて生成

## 結果

- 2回とも終了コード0で完走し、生成物6点（model.stl・model.obj・model.mtl・view_iso.png・view_top.png・view_side.png）が全て生成された
- EXTRACTED_JSON の11値は2回とも同一で、従来記録値とも全て完全一致（両端ギャップ 44.55/94.55 を含む）

## ハッシュ（2回分）

| ファイル | バイト数 | SHA-256（run1） | SHA-256（run2） | 一致 |
| --- | --- | --- | --- | --- |
| model.stl | 272,284 | `5ec8bac81e92fe10f05ee9a6ca236fed06d744ffcfea368490c49335de67a277` | 同左 | ✓ |
| model.obj | 204,441 | `c33ebe8a4f21317fea3e4a7370583fe7f7bf97e12c92d2647dd7afbc8780e537` | 同左 | ✓ |
| model.mtl | 789 | `96d2369507ba73b4e1f4eb18892e46714e507172e0a5d37cb8afd88144d92d74` | 同左 | ✓ |
| view_iso.png | 210,807 | `eb7c644889b570b27763c0d3bef57775fdaf6bbc8076737297d755f5df9b0d8e` | 同左 | ✓ |
| view_top.png | 220,370 | `69b483a4b8a9668d213cfeb8c2349402f45c4da961b53fcb474a8c6a80f40df3` | 同左 | ✓ |
| view_side.png | 165,311 | `667ed7581723b2f98ca8c70486368c65753497b8c66b45021bb085b0d339d261` | 同左 | ✓ |

- model.stl のハッシュは、M17-51 に参考値として記録した Mac 4.2.9＋現行オペレーターの値（272,284 バイト、`5ec8bac8…`）とも一致した
- レンダリング PNG も今回は2回でバイト一致した（PNG は従来、再生成でバイトが変わり得ると記録されてきたため、これは本条件での観測結果として記録するもので、将来の一致を保証するものではない）

## 旧記録との関係

- 旧記録（DGX Blender 4.0.2＋旧オペレーター `bpy.ops.export_mesh.stl` で再生成バイト一致を確認したもの）は置き換えず、本記録は新しい書き出し条件での別記録とする
- STL バイトが旧記録のハッシュと一致しないのは書き出し実装の差によるもので、サイズ・寸法抽出値への影響はない（R33・M17-51 で整理済み）
