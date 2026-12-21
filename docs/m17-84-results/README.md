# M17-84 資産索引 structured_gate_records の対象範囲の読み取り棚卸し更新（2026-12-22）

資産索引（`docs/m17-asset-index.json`）の `structured_gate_records` の対象範囲を、R44（`docs/m17-34-results/`）時点から現行値（documents 99件・対象ディレクトリ88件の状態）で、`scripts/m17_index/generate_index.py` の読み取りと実リポジトリの突合で再確認した記録。生成器の変更は行わない。新しい値や判定は入れていない。

## 抽出の仕組み（生成器の読み取り）

- 対象は生成器に固定で書かれた `COMPARISON = "docs/m17-repro-222-results/comparison.json"` の1ファイルのみで、存在すればその `scorer` から `gate_a` と `gate_b` だけを取り出して格納する。ディレクトリ走査やパターン一致による収集はしていない（R44 時点から不変）
- 索引の格納値は対象ファイルの `scorer` の `gate_a`・`gate_b` と完全一致していることを、実ファイルとの突合で確認した

## 同一ファイル内の未抽出フィールド

- `gate_identical`: 2回の実行でゲート結果が一致したか（値は true）
- `gate_present`: `[true, true]`
- `all_values`: 抽出値の全量照合（leaf_values 265件、equal 265件、different 0件、max_abs_diff 0.0）

これらは対象ファイル自身の中にありながら `structured_gate_records` には取り出されていない、唯一の部分的な未抽出である（R44 時点から不変）。取り出すには生成器の変更が要るため、本棚卸しには含めない。

## 対象が1件であることの根拠

- 索引の文書範囲（`DOCUMENT_PATTERNS`、現行88ディレクトリ）内にある JSON ファイルは4件のみ: 寸法台帳3件（`docs/m16-02-results/reference-sketch.json`、`docs/m16-02-results/plate-height-measurement.json`、`docs/m17-01-input-pack/blind-dimensions.json`。いずれも `dimensions` セクションの対象で、ゲート結果ではない）と `docs/m17-repro-222-results/comparison.json`。構造化されたゲート結果を持つのは comparison.json のみである（実リポジトリ全件突合で確認）。索引ファイル自身（`docs/m17-asset-index.json`）は docs 直下にあり、文書ディレクトリの外にある
- リポジトリ全体でも `comparison.json` という名前のファイルはこの1件のみで、`*score*.json` の類は存在しない
- したがって「1件のみ」は収集漏れではなく、範囲内に構造化ゲート記録を持つファイルが1つしか存在しないことによる（R44 時点の結論と同一）

## 対象外に残る構造化ゲート記録

| 区分 | 内容 |
| --- | --- |
| scorer の実行時 JSON（未コミット） | `scripts/m17_scorer/score_run.py` は結果 JSON を呼び出し側が指定した出力先へ書く。PoC ラウンド1・2（M17-03・M17-07）のスコアリング JSON はリポジトリにコミットされておらず、その結果は README の表として記録され、`gate_records`（表行のテキスト抽出）側で索引に載っている |
| 比較サイクルの comparison.json（未コミット） | `scripts/m17_compare/compare.py` が書く `comparison.json` はサイクル出力ディレクトリ（リポジトリ外）へ生成され、コミットされたものはリポジトリ内に存在しない。その内容は README への転記（M17-08 等）で記録されている。なお compare.py の出力は IoU 等の比較結果であり、scorer 形式のゲート判定とは形式が異なる |
| M9〜M16 期の構造化ゲート記録（索引の文書範囲外） | 名前に gate・verdict・validation を含む JSON が20件ある（`docs/m10-07-results/`〜`docs/m10-10-results/` の final-gates.json・blind-verdict-anonymous.json・validation-final.json、`docs/m11-01-results/`・`docs/m11-02-results/` の validation-final.json、`docs/m10-07-validation.json`、`docs/m9-04-physical-validation-provenance.json`、`configs/` の m10-gate3-baselines-v1.json・m12-01/m12-02 の dimensional-validation 等）。いずれも `DOCUMENT_PATTERNS` の対象外で、索引は M17 期を対象とする設計のため扱わない |

## 整理

- 索引の意図する範囲（M17 期・コミット済み記録）の中では、`structured_gate_records` の対象外に残っている構造化ゲート記録はなかった。唯一の部分的未抽出は、対象ファイル自身の中の `gate_identical`・`gate_present`・`all_values` である
- scorer の実行時 JSON や比較サイクルの出力は「リポジトリにコミットされていない」ことが対象外の理由であり、索引はコミット済み記録の索引である前提に立つ（R44 の整理から不変）
