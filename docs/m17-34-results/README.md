# M17-34 資産索引 structured_gate_records の対象範囲の読み取り棚卸し（2026-12-21）

資産索引（`docs/m17-asset-index.json`）の `structured_gate_records` が現在 `docs/m17-repro-222-results/comparison.json` 1件のみを対象としている範囲の根拠と、構造化されたゲート結果を持つ他の記録が対象外に残っていないかを、`scripts/m17_index/generate_index.py` の読み取りと実リポジトリの突合で洗い出した記録。R41（`gate_records` の棚卸し）の後続。生成器の変更は行わない。新しい値や判定は入れていない。

## 抽出の仕組み（生成器の読み取り）

- 対象は生成器に固定で書かれた `COMPARISON = "docs/m17-repro-222-results/comparison.json"` の1ファイルのみで、存在すればその `scorer` から `gate_a` と `gate_b` だけを取り出して格納する。ディレクトリ走査やパターン一致による収集はしていない
- 同じファイルの `scorer` には他に `gate_identical`（2回の実行でゲート結果が一致したか、値は `true`）・`gate_present`（`[true, true]`）・`all_values`（抽出値の全量）があるが、これらは `structured_gate_records` には**取り出されていない**。対象ファイル内でも抽出は `gate_a`・`gate_b` に限られる

## 対象が1件であることの根拠

- 索引の文書範囲（`DOCUMENT_PATTERNS`）内にある JSON ファイルは、`docs/m17-01-input-pack/blind-dimensions.json`（ブラインド寸法の入力値で、ゲート結果ではない）、`docs/m17-repro-222-results/comparison.json`、索引自身の3つだけで、構造化されたゲート結果を持つのは comparison.json のみである（実リポジトリ全件突合で確認）
- したがって「1件のみ」は収集漏れではなく、範囲内に構造化ゲート記録を持つファイルが1つしか存在しないことによる

## 対象外に残る構造化ゲート記録

| 区分 | 内容 |
| --- | --- |
| scorer の実行時 JSON（未コミット） | `scripts/m17_scorer/score_run.py` は結果 JSON を呼び出し側が指定した出力先へ書く。PoC ラウンド1・2（M17-03・M17-07）のスコアリング JSON はリポジトリにコミットされておらず、その結果は README の表として記録され、`gate_records`（表行のテキスト抽出）側で索引に載っている。リポジトリ内に `*score*.json` の類は存在しない |
| 比較サイクルの comparison.json（未コミット） | `scripts/m17_compare/compare.py` が書く `comparison.json` はサイクル出力ディレクトリ（リポジトリ外）へ生成され、コミットされたものはリポジトリ内に存在しない（ファイル名での全件検索で、存在するのは repro-222 の1件のみ）。その内容は README への転記（M17-08 等）で記録されている。なお compare.py の出力は IoU 等の比較結果であり、scorer 形式のゲート判定とは形式が異なる |
| M9〜M16 期の構造化ゲート記録 | `docs/m10-07-results/final-gates.json`・`validation-final.json`・`blind-verdict-anonymous.json` など、構造化されたゲート・判定 JSON が多数あるが、いずれも `DOCUMENT_PATTERNS` の対象外である。索引は M17 期を対象とする設計（R41 の整理どおり）で、M17 以前のゲート記録は索引では扱わない |

## 整理

- 索引の意図する範囲（M17 期）の中では、`structured_gate_records` の対象外に残っている構造化ゲート記録はなかった。唯一の部分的未抽出は、対象ファイル自身の中の `gate_identical`・`gate_present`・`all_values` で、これらを取り出すには生成器の変更が要るため本棚卸しには含めない
- scorer の実行時 JSON や比較サイクルの出力は「リポジトリにコミットされていない」ことが対象外の理由であり、索引はコミット済み記録の索引である前提に立つ
