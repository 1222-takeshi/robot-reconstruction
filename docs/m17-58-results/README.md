# M17-58 base_v2 スクリプトの再生成バイト一致の記録取り直し（2026-12-22）

R64 の手順で `build_robot_base_v2.py` について、新しい書き出し条件（Mac Blender 4.2.9 LTS＋現行オペレーター）での再生成バイト一致を取り直した記録。スクリプト・値・評価定義の変更は含まない。

## 書き出し条件（明記）

- Blender: Mac Blender 4.2.9 LTS（`~/Applications/Blender.app`）
- STL 書き出し: `bpy.ops.wm.stl_export`（R61 移行後の現行オペレーター）
- 対象: `scripts/m17_model/build_robot_base_v2.py` の `main()` 全体（`--background --python-exit-code 1`、引数は `--out-dir` のみで既定寸法）
- 出力はリポジトリ外へ2回分けて生成

## 結果

- 2回とも終了コード0で完走し、生成物6点が全て生成され、**6点全てが2回でバイト一致**した
- EXTRACTED_JSON の11値は2回とも同一で、R36 の記録値と全て完全一致（両端ギャップ 44.55/94.55 を含む）
- model.stl から算出した総体積は 168,541.5 mm³ で、記録された部品別体積の合計と一致した

| ファイル | バイト数 | SHA-256（run1＝run2） | 一致 |
| --- | --- | --- | --- |
| model.stl | 296,984 | `6bff215423e940fff00c8bcc44ae96764a1dfc589608998a93a6cc38fb54406d` | ✓ |
| model.obj | 222,337 | `fd93d93288b9965bbdf8540ebe89a86e54affdb47c5f218749d3ed8649503420` | ✓ |
| model.mtl | 789 | `96d2369507ba73b4e1f4eb18892e46714e507172e0a5d37cb8afd88144d92d74` | ✓ |
| view_iso.png | 211,593 | `8d401e3c64e08b4c34f9331251f068162bd39c1044d49e69b2a6a4d8a9df7c6b` | ✓ |
| view_top.png | 221,123 | `e4740948cc9f165b8c1bcd8b9d8b4bd53595d39841cd5a6da290ea9f9e73ba70` | ✓ |
| view_side.png | 165,311 | `eb5094b986cf813218c1d2da4aecb952985527201b517b0743c88c49c05262cf` | ✓ |

- model.mtl のハッシュは base（M17-54）の model.mtl と同一である（素材定義が共通のため）
- PNG も今回は2回でバイト一致したが、M17-57（top・mount）では一致しなかった例があり、将来の一致を保証するものではない

## 旧記録との関係

- 旧記録（DGX Blender 4.0.2＋旧オペレーター）は置き換えず、本記録は新しい書き出し条件での別記録とする
- STL バイトが旧記録のハッシュと一致しないのは書き出し実装の差によるもので、サイズ・寸法抽出値・体積への影響はない（R33・M17-51 で整理済み）
