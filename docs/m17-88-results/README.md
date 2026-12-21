# M17-88 資産索引の全セクション棚卸しの統合現行化（2026-12-22）

資産索引（`docs/m17-asset-index.json`、スキーマ `m17-asset-index/1`）の全6セクションについて、対象範囲の決まり方と対象外の線引きを、R55（`docs/m17-45-results/`、当時 documents 60件）から現行値（documents 103件）で1枚に統合し直した整理記録。入力は R91（`docs/m17-81-results/`）・R92（`docs/m17-82-results/`）・R94（`docs/m17-84-results/`）・R95（`docs/m17-85-results/`）・R97（`docs/m17-87-results/`）の各セクション現行化記録で、新規の調査は含まない。生成器（`scripts/m17_index/generate_index.py`）の変更は行わない。

## 全セクションの範囲一覧

| セクション | 決まり方 | 現在の内容 | 範囲内の取りこぼし | 出典 |
| --- | --- | --- | --- | --- |
| `documents` | `DOCUMENT_PATTERNS` の8パターンに一致するディレクトリ配下の全ファイル（再帰）。パターン一致の新規ディレクトリは自動で入る | 103件（R97 の記録追加後・本記録の追加前）。対象ディレクトリは92件 | なし。再生成と列挙の突合で確認済み | R91 |
| `captures` | 固定ファイル `docs/m17-01-input-pack/README.md` の表行で、6セルかつ先頭セルが大文字1文字の行のみ | 2件（A 420・Upright／B 370・Upside-down）。Photo inputs 表のデータ2行と完全一致 | なし。同 README の他の表（3列）は条件外 | R95 |
| `dimensions` | `DIMENSION_LEDGERS` の3ファイル固定（`docs/m16-02-results/reference-sketch.json`・`plate-height-measurement.json`、`docs/m17-01-input-pack/blind-dimensions.json`。索引内キー数 2・3・5） | 3台帳 | なし。文書範囲内の JSON はこの3台帳と比較結果・索引自身だけ | R95 |
| `model_scripts` | `scripts/m17_model/*.py` の glob（base・base_v2・top・mount の4ファイル）。同ディレクトリへの追加は自動で入る | 4件、実在と一致 | なし | R95 |
| `gate_records` | 対象ディレクトリの `README.md` のみの表行で、ゲートトークンを含む行をファイル名・行番号つきで抽出 | 66行・出典12ファイル（うち1行は R92 の記録の引用文が機械的に抽出された自己言及分で、ゲート判定そのものではない） | 範囲内（対象 README の表行）はなし | R97 |
| `structured_gate_records` | 固定ファイル `docs/m17-repro-222-results/comparison.json` の `scorer` から `gate_a`・`gate_b` のみ | 1ファイル分 | 対象範囲内に構造化ゲート記録を持つファイルはこの1件のみ。ただし同ファイル内の `gate_identical`・`gate_present`・`all_values` は未抽出（部分的な未抽出として明記） | R94 |

## 対象外の線引き（全セクション共通の前提）

- 索引は「M17 期のコミット済み記録」の索引である。M9〜M16 期（旧再構成トラック）の記録は、寸法の正本である M16-02 と、比較サイクルの前提として個別に指名されたもの以外は対象に入らない。旧トラック期の結果文書（`documents` の対象外だけで143ファイル）、構造化ゲート JSON（`docs/m10-07-results/final-gates.json` 等）、撮影記録はいずれも対象外で、これは設計上の線引きである
- リポジトリにコミットされていないものは対象にしない。scorer の実行時 JSON、比較サイクルの出力 `comparison.json`、撮影パッケージ実物（`capture-data/`、git 管理外）がこれにあたる。それらの内容は README への転記や別単位の実物確認で記録されている
- 判定の定義そのものは結果記録ではないため対象にしない。ルーブリック定義ファイルの表行（`gate_records` の観点）、configs の検証プロトコル（`dimensions` の観点）がこれにあたる
- 置き場所が系列外の文書は対象にしない。`docs/m17-fitcheck`（4件）、`docs/design`（2件）、`docs/` 直下の単独ファイル（69件）がこれにあたる
- 実装側の写しや消費側は対象にしない。モデルスクリプト内の寸法定数（`dimensions` の観点）、`m17_poc/build_model.py`（PoC 記録）・`render_views.py`（消費側）等（`model_scripts` の観点）がこれにあたる
- 本文中の判定文（表行でない記述）は `gate_records` に載らない。表に書かれたゲート行の索引であり、ゲート判定の全量ではない

## まとめ

- 全6セクションとも、決まり方（パターン／固定ファイル／glob／表行抽出）が生成器に明示されており、範囲内の取りこぼしは `structured_gate_records` の同ファイル内の部分的未抽出を除いてなかった。R55 時点の結論は、件数が documents 60件から103件へ増えた現行値でもそのまま成り立つ
- `gate_records` の行数は R55 時点の42行から66行へ増えたが、増加分は再生成記録の追加（+23行）と自己言及分（+1行）で、ゲート判定そのものは増えていない。行数だけを見て判定の増減と読まないこと
- 対象外は「M17 期・コミット済み・結果記録」という3つの前提による線引きで一貫している。範囲を広げる場合は生成器の変更が要り、本整理には含めない
- 索引のドリフト検出は CI に組み込み済み（R15）で、対象ファイルの追加・変更は再生成との差分で検出される。本記録の追加でも索引は再生成され、`documents` は増える
