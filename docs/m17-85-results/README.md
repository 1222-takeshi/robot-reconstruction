# M17-85 資産索引 captures・dimensions・model_scripts の読み取り棚卸し現行化（2026-12-22）

資産索引（`docs/m17-asset-index.json`）の `captures`・`dimensions`・`model_scripts` の3セクションについて、R47・R48・R49（`docs/m17-37-results/`・`docs/m17-38-results/`・`docs/m17-39-results/`）時点から現行値（documents 100件の状態）で、`scripts/m17_index/generate_index.py` の読み取りと実リポジトリの突合で再確認した記録。生成器の変更は行わない。新しい値や判定は入れていない。

## captures

- 抽出元は生成器に固定で書かれた入力パック README（`docs/m17-01-input-pack/README.md`）のみ。規則は「表行のセルが6つで、最初のセルが大文字1文字」である
- 同 README の表行は全29行で、規則に一致するのは Photo inputs 表の2行だけだった（A: 420フレーム・Upright、B: 370フレーム・Upside-down）。他の表（Dimension table、Unknown and image-estimated items、Coordinates and units）は規則に一致する行を持たない
- 索引の `captures` 2件はこの2行と完全一致しており、**取りこぼしはない**（R47 時点の結論と同一）

範囲外（R47 時点から不変）: 凍結元の `configs/m10-frozen-inputs-v1.json`、実物の `.rrcapture` パッケージ、M17 以前の記録は抽出元ではない。索引の captures は入力パック README の転記である

## dimensions

- 対象は生成器に固定で書かれた `DIMENSION_LEDGERS` の3ファイルのみで、索引には各ファイルの JSON がそのまま格納されている（実ファイルとの突合で完全一致を確認）
- 台帳ごとの最上位キー数: `docs/m16-02-results/reference-sketch.json` 2件（consistency、parameters_mm）、`docs/m16-02-results/plate-height-measurement.json` 3件（floor_to_plate_top_readings_mm、note、source）、`docs/m17-01-input-pack/blind-dimensions.json` 5件（dimensions、input_table_provenance、purpose、source、unit）
- 索引の文書範囲内にある JSON は4件のみ（台帳3件と比較結果の comparison.json、および文書ディレクトリ外の索引自身）で、寸法台帳に当たるものの取りこぼしはない（R48 時点の結論と同一）

範囲外（R48 時点から不変）: M9〜M16 期の ground-truth 系 JSON（文書範囲外）、`configs/` の検証プロトコル（台帳ではない）、モデルスクリプト内の寸法定数（実装側の写し）、入力パック README の寸法表（人間向けで、正は JSON 側）

## model_scripts

- 対象は `scripts/m17_model/*.py` の glob で、現行は4件（`build_mount_example.py`、`build_robot_base.py`、`build_robot_base_v2.py`、`build_robot_top.py`）。索引の4件（パス・バイト数・ハッシュ）と完全一致しており、**取りこぼしはない**（R49 時点の結論と同一）
- glob のため、同ディレクトリへ将来追加されたファイルは自動で対象に入る

範囲外（R49 時点から不変）: `scripts/m17_poc/build_model.py`（PoC の記録）、`scripts/m17_blender_plate.py`（単発の検証）、`scripts/m17_compare/render_views.py`（利用側）、その他の基盤・旧トラック期スクリプト。維持モデルと混同されるものはない

## 整理

- 3セクションとも、抽出範囲は生成器に固定された入力（README 1件・台帳 JSON 3件・glob 1件）で決まっており、現行値でも範囲内の取りこぼしはなかった。R47〜R49 の棚卸し結論は現行でもそのまま成り立つ
- 範囲の拡張（凍結元や実パッケージからの抽出、他ディレクトリのスクリプトの追加）は生成器の変更になるため、本棚卸しには含めない
