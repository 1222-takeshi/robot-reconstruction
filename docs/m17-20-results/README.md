# M17-20 render_views.py のMac実行前提の読み取り棚卸し（2026-12-21）

比較サイクルのレンダリング段 `scripts/m17_compare/render_views.py` をMac（MacBook Pro、Blender 4.2.9 LTS）で実走するための前提を読み取り専用で洗い出した記録。環境変更・実走は行っていない。新しい値や判定は入れていない。R25（`docs/m17-18-results/`）の未確認点のうち本スクリプトに関する分の切り分けである。

## render_views.py 本体の前提

| 項目 | 内容 | Macでの状況 |
| --- | --- | --- |
| 実行形態 | Blender内蔵Pythonで実行（`bpy`・`mathutils` を使用） | Blender.app 4.2.9 LTS で実行可能（R25・R28で動作確認済み） |
| 同一ディレクトリのモジュール | `alignment.py`・`compare_logic.py` を自ディレクトリを `sys.path` へ入れて読み込む。両方とも純stdlibで、numpy・Pillowは不要 | 追加依存なし |
| 入力 | `--selection`（フレーム選択JSON）、`--base-script`、full時は `--top-script`、`--out-dir` | selection JSONはホスト側Python（`list_frames.py` 等）が生成する。そちらの前提はR25記録どおり（numpy・Pillow入りの環境が未充足） |
| レンダリング | Workbenchエンジン（`BLENDER_WORKBENCH`）、flat shading、`scene.display.shading` の色切替、IDパスは view transform を `Raw` へ一時変更しディザ無効化 | APIはいずれも4.2.9に存在する。ただし実走は未実施で、macOS（Metal）での描画結果がDGX（Linux／EGL）と画素レベルで一致するかは未確認 |
| DGX前提の記述 | 本体にDGX固有パス・EGL・絶対パスの前提はない | 該当なし |

## モデルスクリプト読み込みの切り分け（R28との関係）

- `render_views.py` はモデルスクリプトを末尾の `main()` を除いてライブラリとして読み込む（`load_library`）。R28で判明したSTL旧オペレーター `bpy.ops.export_mesh.stl` は各モデルスクリプトの `main()` 内にのみあり、ライブラリ読み込みでは実行されない。したがって同オペレーターは `render_views.py` の実行を妨げない
- 形状生成関数側の `bpy.ops` は `wm.read_factory_settings` と `object.modifier_apply`（top／mount側）のみで、いずれも4.2.9に存在する。base側の形状生成はR28スモークで4.2.9での動作を確認済み。full側（`build_robot_top.py` の装備生成関数）の4.2.9での動作は未確認

## 起動経路（run_cycle.sh）側のDGX前提

| 箇所 | DGX前提 | Macでの扱い |
| --- | --- | --- |
| `M17COMPARE_BLENDER` 既定値 | DGXのユーザ空間Blender 4.0.2ラッパー `~/rr185-run/run-blender.sh`（Macに存在しない） | 環境変数で Blender.app 内の実行ファイルへ差し替えるのが候補。差し替え時の動作は未検証 |
| `M17COMPARE_PY` 既定値 | `~/m17compare/venv/bin/python`（Macに存在しない） | numpy・Pillow入りの環境が別途要る（環境変更のため本棚卸しの対象外） |
| surfacelessフォールバック（R21） | EGL前提の再試行経路 | macOS（Metal）では該当しない。Mac側で同種の描画失敗が起きるかは未確認 |

## Mac実走までの残作業（具体化）

1. ホスト側Python環境（numpy・Pillow）の用意 — 環境変更を伴うため、実施は承認・判断の対象として本棚卸しでは扱わない
2. `M17COMPARE_BLENDER` に Blender.app の実行ファイルを指定した起動確認（render_views.py 単体の短い実走）
3. full側の形状生成関数（`build_robot_top.py`）の Blender 4.2.9 での動作確認
4. Mac実走のレンダリング結果と従来記録（R10・R12のIoU等）との照合 — 版差・プラットフォーム差をまたぐ再現性の確認

## DGXでないとできない分の切り分け（更新）

- `render_views.py` の実走自体にDGX必須の要素は本棚卸しでは見つからなかった。残る前提は上記1〜4で、いずれもMac側で進められる（1は環境変更の判断が前提）
- 過去サイクルの実物 `comparison.json` の再検証だけはDGX側保管ファイルが要る（R22記録どおり、変更なし）
