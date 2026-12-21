# M17-57 top・mount スクリプトの再生成バイト一致の記録取り直し（2026-12-22）

R64 の手順を `build_robot_top.py` と `build_mount_example.py` へ広げ、新しい書き出し条件（Mac Blender 4.2.9 LTS＋現行オペレーター）での再生成結果を取り直した記録。スクリプト・値・評価定義の変更は含まない。

## 書き出し条件（明記）

- Blender: Mac Blender 4.2.9 LTS（`~/Applications/Blender.app`）
- STL 書き出し: `bpy.ops.wm.stl_export`（R61 移行後の現行オペレーター）
- 対象: 両スクリプトの `main()` 全体（`--background --python-exit-code 1`、引数は `--out-dir` のみ）
- 出力はリポジトリ外へ2回分けて生成

## build_robot_top.py

- 2回とも終了コード0で完走し、生成物6点（model_top.stl・model_top.obj・model_top.mtl・view_iso.png・view_top.png・view_side.png）が全て生成された
- EQUIPMENT_JSON の装備6点の bounds は2回とも同一で、R30 の記録値と全て完全一致（差0.0）。FIT は全項目 true
- バイト一致: model_top.mtl のみ一致。model_top.stl・model_top.obj・PNG 3点は2回でバイトが一致しなかった
  - model_top.stl はサイズ（309,984 バイト）と三角形数（6,198）が2回で一致し、総体積も 353,520.3 mm³ で一致した。差は末尾付近の三角形の並びの差に局在する（`cmp` の差異バイト 22,256 点が後半に集中）
  - model_top.obj は 241,707／241,706 バイトで、差は頂点・法線の並び順の差（ソート後の差分も並び替えに由来）
  - すなわち top については、形状（bounds・体積・三角形数）は再現するが、生成物のバイト列は実行ごとに変わり得る、という観測結果を記録する

| ファイル | バイト数（run1／run2） | SHA-256（run1） | バイト一致 |
| --- | --- | --- | --- |
| model_top.stl | 309,984／309,984 | `cb3d66aaab04ecfe1149b38b3a0222b54b06c428e70c319670896c8eaba8804e` | ✗（形状は一致） |
| model_top.obj | 241,707／241,706 | `e4b21eb4aca1e12c45d63955c3a2ab461454a60e42682c87e44f0bfbd0a12e48` | ✗（並び順の差） |
| model_top.mtl | 2,093／2,093 | `75a1084278740bba4fb0eb85e2acd457ceda421d961df06809111d677dadcad2` | ✓ |
| view_iso.png | 220,089／220,089 | `fae889cad02f80e72599fbedc99a536462307d8e0ed81d7302539af04db40e85` | ✗ |
| view_top.png | 220,385／220,385 | `abe0dc508c8d7ffa432595539672740272c5fda2210418f8a90116c7fe52beee` | ✗ |
| view_side.png | 176,908／176,908 | `fe00cfcfbba48e7d90422211dde8a9222f38ca21132f9931628e574c1fe9c224` | ✗ |

## build_mount_example.py

- 2回とも終了コード0で完走し、生成物5点（mount.stl・mount.obj・mount.mtl・view_iso.png・view_top.png）が全て生成された
- EXTRACTED_JSON は2回とも同一で、記録値と全て完全一致: bounds (46.0, −45.0, 13.2)〜(86.0, 45.0, 62.2)、体積 22,928.0 mm³、非多様体辺 0、連結成分数 1
- バイト一致: メッシュ系3点（mount.stl・mount.obj・mount.mtl）は2回でバイト一致。PNG 2点はサイズが同じでもバイトは一致しなかった

| ファイル | バイト数 | SHA-256（run1＝run2、一致分のみ） | バイト一致 |
| --- | --- | --- | --- |
| mount.stl | 9,284 | `34fdf340f888f814703ffb14f0240681e341621dd11f2b73a83b8ec6bc772bf8` | ✓ |
| mount.obj | 4,985 | `4aea4d916325cf9872263489bcaf49608185f605b863bc2461bd9f379ec626fc` | ✓ |
| mount.mtl | 240 | `2af819f57215f9bdcf06597892b4a615822aeb35be1cd29f9506c71b49503631` | ✓ |
| view_iso.png | 205,103 | （run1）`fece1ea4c258c06a8dc3a1922247bee8b753819b8c39a0f34334ce4e7a6bd973` | ✗ |
| view_top.png | 190,923 | （run1）`fbf5406bd1ec61ac50ab2072e9a02c99af31ee53bd7b027704e17e061f897228` | ✗ |

## 旧記録との関係

- 旧記録（DGX Blender 4.0.2＋旧オペレーター）は置き換えず、本記録は新しい書き出し条件での別記録とする
- PNG のバイトは R64（base）では2回で一致したが、本記録の top・mount では一致しなかった。PNG のバイト一致は条件・対象により変わり得る観測事項であり、照合は値（bounds・体積・抽出値）で行うという R56 の整理と整合する
