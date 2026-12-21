# M17-31 資産索引 gate_records の対象範囲の読み取り棚卸し（2026-12-21）

資産索引（`docs/m17-asset-index.json`）の `gate_records` がどの文書を対象に何を抽出しているかを、`scripts/m17_index/generate_index.py` の読み取りと実リポジトリの突合で洗い出した記録。生成器の変更は行わない。新しい値や判定は入れていない。

## 抽出の仕組み（生成器の読み取り）

- 対象ディレクトリは `DOCUMENT_PATTERNS`（`docs/m16-02-results`、`docs/m17-01-input-pack`、`docs/m17-*-results`、`docs/m17-06-rubric-v2`、`docs/m17-repro-222-results`、`docs/m18-00-design`、`docs/m18-01-b0-audit`、`docs/m18-02-so101-identity`）に一致する33ディレクトリ
- 対象ファイルは各ディレクトリの `README.md` **のみ**で、その中の Markdown 表行（`|` で始まる行）のうち、トークン `pass`・`PASS`・`FAIL`・`✓`・`✗`・`fail` のいずれかを含む行を、ファイル名と行番号つきで抽出する
- 構造化されたゲート記録は別枠（`structured_gate_records`）で、`docs/m17-repro-222-results/comparison.json` の scorer の `gate_a`・`gate_b` のみ

## 現在の抽出結果

- `gate_records` は41行で、出典は7ファイルに限られる: `docs/m17-03-results/README.md` 10行、`docs/m17-04-results/README.md` 9行、`docs/m17-05-results/README.md` 4行、`docs/m17-07-results/README.md` 11行、`docs/m17-08-results/README.md` 1行、`docs/m17-09-results/README.md` 4行、`docs/m17-11-results/README.md` 2行
- 対象範囲内（対象ディレクトリの README.md の表行）については、トークンを含む表行は全て抽出されており、**範囲内の未抽出はなかった**（実リポジトリ全件突合で確認）
- なお本記録自体も対象ディレクトリの README であり、下の表にトークンを含む行があるため、本記録の追加で `gate_records` は42行・出典8ファイルになる（自己言及的な1行を含む）。上記の41行・7ファイルは本記録の追加前の状態である

## 範囲外に残るもの

| 区分 | 内容 |
| --- | --- |
| 対象ディレクトリ内の README 以外のファイル | `docs/m17-01-input-pack/evaluation-rubric.md` に2行、`docs/m17-06-rubric-v2/evaluation-rubric-v2.md` に13行のトークン含有表行がある。いずれもルーブリック（判定基準の定義）の行で、ゲート結果の記録ではないため、結果記録としての未抽出には当たらない |
| 表行でない形のゲート判定 | `docs/m17-10-results/README.md` の「Gate: PASS.」のような本文中の判定文は、表行でないため抽出されない。対象範囲の文書でも、判定が本文に書かれたものは `gate_records` に載らない |
| m17-12 以降の結果文書 | `docs/m17-12-results/` 以降の README にはトークンを含む表行自体がなく（比較記録が中心でゲート判定を含まない）、未抽出のゲート行はなかった |
| 索引の対象外の文書群 | M9〜M16 期の結果文書（`docs/m16-01-results/README.md` の9行、`docs/m14-02-results/README.md` の9行など、計15ファイルにトークン含有表行がある）は、`DOCUMENT_PATTERNS` の対象外のため索引自体に含まれない。これは索引の対象範囲の設計どおりで、M17 以前のゲート記録は索引では扱わない |

## 整理

- `gate_records` は「M17 期の対象 README の表に書かれたゲート行」の索引であり、ゲート判定の全量ではない。本文中の判定文と M17 以前の記録は対象外であることを前提に読む必要がある
- 範囲内の未抽出はなく、範囲の拡張（本文判定の抽出や M16 以前への拡張）は生成器の変更になるため、本棚卸しには含めない
