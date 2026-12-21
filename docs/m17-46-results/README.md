# M17-46 Mac実走済みスモーク群の統合整理（2026-12-21）

Mac（MacBook Pro）の Blender 4.2.9 LTS で実走済みのモデル生成・レンダリングのスモーク結果を、対象スクリプト別に既存記録から1枚へ統合した整理記録。入力は R28（`docs/m17-19-results/`）・R30（`docs/m17-21-results/`）・R34（`docs/m17-24-results/`）・R36（`docs/m17-26-results/`）・R37（`docs/m17-27-results/`）・R39（`docs/m17-29-results/`）・R42（`docs/m17-32-results/`）で、新規の実走は含まない。モデル・評価定義の変更は含まない。

## 統合表（対象スクリプト別）

| 対象 | 単位 | 実行経路 | 照合した記録 | 一致状況 |
| --- | --- | --- | --- | --- |
| `scripts/m17_model/build_robot_base.py`（維持モデル base） | R28 | `main()` の無変更実行は STL 書き出しで失敗（下記）。一時コピーで STL の1行だけ現行オペレーターへ差し替えた実行は終了コード0 | `docs/m17-04-results/` の抽出値（DGX Blender 4.0.2） | 抽出11値が全て完全一致（差0.0）。うち両端ギャップは閉合差配分で基準値比 +0.25 mm（記録どおり）。STL はサイズ一致・ハッシュ相違、OBJ／MTL は版数コメント行で +4バイト |
| `scripts/m17_model/build_robot_top.py`（装備、full 側） | R30 | ライブラリ読み込み経路（末尾の `main()` を除く実行）。無変更で終了コード0 | `docs/m17-05-results/` の装備 bounds（Issue #210 の配置訂正を含む） | 装備6点（BatteryBox・ControlBoard・ConnectorBlock・Motor_Left・Motor_Right・Caster）の bounds が全て完全一致（差0.0）。非多様体辺は装備6点・base 部品4点の全てで0 |
| `scripts/m17_model/build_mount_example.py`（センサーマウント） | R34 | ライブラリ読み込み経路で `build_mount()` を実行。無変更で終了コード0 | `docs/m17-05-results/` のマウント記録 | bounds（46.0, −45.0, 13.2）〜（86.0, 45.0, 62.2）mm・外形 40.0 × 90.0 × 49.0 mm・体積 22,928 mm³・非多様体辺0・連結成分数1 が全て完全一致（差0.0） |
| `scripts/m17_model/build_robot_base_v2.py`（変種） | R36 | ライブラリ読み込み経路。無変更で終了コード0 | `docs/m17-10-results/` の抽出値とプレート体積 | 抽出11値が全て完全一致（差0.0）。プレート体積 62,945.4 mm³ が記録 62,945 mm³ と一致し、三日月縁・スロット・小穴を含む変種固有形状の生成を体積でも確認。タイヤ体積 左右 51,104.5 mm³、車軸 3,387.1 mm³、非多様体辺は全4部品で0 |
| `scripts/m17_poc/build_model.py`（PoC ラウンド2の最良ラン L1 の保管コード） | R37 | ライブラリ読み込み経路。無変更で終了コード0 | `docs/m17-07-results/` の抽出値、`docs/m17-10-results/` の v1 プレート体積 | 抽出11値が全て完全一致（差0.0、両端ギャップ 44.55／94.55 を含む）。プレート体積 64,271.5 mm³ が v1 形状の記録 64,271 mm³ と一致。タイヤ・車軸の体積は R36 と同値、非多様体辺は全4部品で0 |
| `scripts/m17_compare/render_views.py`（base） | R39 | Blender バイナリ直接指しで実走（selection は R35 の Mac 生成物）。終了コード0 | `docs/m17-28-results/` の受入条件案5項目、`docs/m17-08-results/` の DGX 実行時ハッシュ | 条件案5項目すべて一致。`bbox.json` の SHA-256 が DGX（Blender 4.0.2）実行時の記録とバイト単位で完全一致。PNG はバイト照合の対象外 |
| `scripts/m17_compare/render_views.py`（full） | R42 | Blender バイナリ直接指し＋`--top-script` 指定で実走。終了コード0 | `docs/m17-28-results/` の受入条件案5項目（full 読み替え） | 条件案5項目すべて一致。bbox の X・Y は base と同一、Z 最大 39.7 mm が BatteryBox 上面の記録値（R30）と一致。full の `bbox.json` には DGX 側ハッシュ記録がないためバイト照合はしていない |

## 共通の所見

- 寸法・形状の値（抽出値・bounds・体積）は、対象7件すべてで記録値と完全一致した。Mac Blender 4.2.9 と DGX Blender 4.0.2 の版差をまたいでも、モデル生成とレンダリングの幾何結果は変わっていない
- ファイルのバイトは版差で変わる。STL はサイズ一致でもハッシュが異なり、OBJ／MTL は版数コメント行で +4バイトになる。一方で `bbox.json`（base）はバイト単位で一致した。したがって照合は原則として値で行い、バイト一致は得られた場合の参考とする
- 唯一の未達は維持スクリプトの `main()` 全体実行で、STL 旧オペレーター `bpy.ops.export_mesh.stl`（Blender 4.2 で削除）が書き出し段で妨げになる。ライブラリ読み込み経路では全対象が無変更で動いた。旧オペレーターの影響棚卸しは R33（`docs/m17-23-results/`）、到達範囲の境界整理は R40（`docs/m17-30-results/`）にある。現行オペレーターへの移行は維持スクリプトの変更になるため、本整理には含めない

## 未確認のまま残るもの

- 版差をまたぐレンダリング画素・IoU の再現性は未確認。スモーク群は幾何と bbox までの照合で、後段（写真マスク＋比較）まで通した照合は numpy 環境の用意（R54 の手順設計）が前提になる
- 各スクリプトの `main()` 全体（STL／OBJ 書き出しとレンダリングまで）の Mac 実行は、STL 旧オペレーターのため未実施のままである
