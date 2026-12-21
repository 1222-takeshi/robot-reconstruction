# M17-39 資産索引 model_scripts の対象範囲の読み取り棚卸し（2026-12-21）

資産索引（`docs/m17-asset-index.json`）の `model_scripts` セクションが `scripts/m17_model/*.py` のみを対象とする範囲と、モデル生成に関わる他のスクリプトが対象外である線引きを、生成器 `scripts/m17_index/generate_index.py` とスクリプト群の読み取りで整理した記録。R48（dimensions）の棚卸し系列の後続。生成器の変更は含まない。

## 現在の対象（4ファイル）

生成器は `scripts/m17_model/*.py` を glob で列挙し、各ファイルのバイト数と SHA-256 だけを記録する（内容の解析はしない）。現在の索引の対象は次の4件で、実在ファイルと一致する。

| ファイル | 役割 |
| --- | --- |
| `scripts/m17_model/build_robot_base.py` | 維持モデル本体（base） |
| `scripts/m17_model/build_robot_base_v2.py` | 板輪郭の変種（スロット・小穴を含む） |
| `scripts/m17_model/build_robot_top.py` | 装備モデル（full） |
| `scripts/m17_model/build_mount_example.py` | 治具（センサマウント）の例 |

この4件が「現行の維持モデル」の範囲であり、索引の `model_scripts` はその版管理（ハッシュによる同一性確認）のためにある。R3 の再現性検査や R28・R30・R34・R36 の Mac スモークも、この4件を対象に実施された。

## 対象外（設計上の線引き）

| 対象外 | 線引き |
| --- | --- |
| `scripts/m17_poc/build_model.py` | PoC ラウンド2の最良ランとして保存された生成物。採用パイプラインの記録であり、維持モデルではない（R37 で Mac スモークの対象にはなったが、索引上はモデルではなく PoC 記録として扱う） |
| `scripts/m17_blender_plate.py` | A1（#185）で Blender 実行経路を検証した初期の板スクリプト。検証用の単発スクリプトで、維持モデルの前身として記録に残る |
| `scripts/m17_compare/render_views.py` | モデルスクリプトをライブラリとして読み込みレンダリングする消費側。モデル生成そのものではなく、比較基盤側のスクリプト |
| `scripts/m17_scorer/`・`scripts/m17_fitcheck/`・`scripts/m17_checklist`・`scripts/m17_index/` | 採点・フィット確認・チェックリスト・索引生成という周辺基盤であり、モデル生成には関わらない |
| `scripts/m16_reference_sketch.py` ほか M16 期以前のスクリプト群 | 旧再構成トラックの生成物。M17 の維持モデルの範囲外 |

## 整理

- `model_scripts` の範囲は「M17 の維持モデルが置かれたディレクトリ」に一致しており、glob のため同ディレクトリへ新しい維持スクリプトが追加されれば自動で索引に載る（生成器の変更は不要）
- 対象外のスクリプトはいずれも、PoC 記録・検証用単発・消費側・周辺基盤・旧トラックのいずれかであり、維持モデルと混同するものはない。モデル生成に関わるスクリプトで、索引の他のセクション（documents 等）にも現れないものはない
