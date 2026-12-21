# M17-45 資産索引の全セクション棚卸しの統合整理（2026-12-21）

資産索引（`docs/m17-asset-index.json`、スキーマ `m17-asset-index/1`）の全6セクションについて、対象範囲の決まり方と対象外の線引きを既存の棚卸し記録から1枚に統合した整理記録。入力は R41（`docs/m17-31-results/`）・R44（`docs/m17-34-results/`）・R47（`docs/m17-37-results/`）・R48（`docs/m17-38-results/`）・R49（`docs/m17-39-results/`）・R52（`docs/m17-42-results/`）で、新規の調査は含まない。生成器（`scripts/m17_index/generate_index.py`）の変更は行わない。

## 全セクションの範囲一覧

| セクション | 決まり方 | 現在の内容 | 範囲内の取りこぼし | 出典 |
| --- | --- | --- | --- | --- |
| `documents` | `DOCUMENT_PATTERNS` の8パターンに一致するディレクトリ配下の全ファイル（再帰）。パターン一致の新規ディレクトリは自動で入る | 60件（R54 の記録追加後・本記録の追加前） | なし。再生成と列挙の突合で確認済み | R52 |
| `captures` | 固定ファイル `docs/m17-01-input-pack/README.md` の表行で、6セルかつ先頭セルが大文字1文字の行のみ | 2件（A 420・Upright／B 370・Upside-down）。Photo inputs 表のデータ2行と完全一致 | なし。同 README の他の表（3列）は条件外 | R47 |
| `dimensions` | `DIMENSION_LEDGERS` の3ファイル固定（`docs/m16-02-results/reference-sketch.json`・`plate-height-measurement.json`、`docs/m17-01-input-pack/blind-dimensions.json`。索引内キー数 2・3・5） | 3台帳 | なし。文書範囲内の JSON はこの3台帳と比較結果・索引自身だけ | R48 |
| `model_scripts` | `scripts/m17_model/*.py` の glob（base・base_v2・top・mount の4ファイル）。同ディレクトリへの追加は自動で入る | 4件、実在と一致 | なし | R49 |
| `gate_records` | 対象ディレクトリの `README.md` のみの表行で、ゲートトークンを含む行をファイル名・行番号つきで抽出 | 42行・出典8ファイル（本記録群の追加前は41行・7ファイルで、R41 の記録自体の自己言及的な1行が加わった） | 範囲内（対象 README の表行）はなし | R41 |
| `structured_gate_records` | 固定ファイル `docs/m17-repro-222-results/comparison.json` の `scorer` から `gate_a`・`gate_b` のみ | 1ファイル分 | 対象範囲内に構造化ゲート記録を持つファイルはこの1件のみ。ただし同ファイル内の `gate_identical`・`gate_present`・`all_values` は未抽出（部分的な未抽出として明記） | R44 |

## 対象外の線引き（全セクション共通の前提）

- 索引は「M17 期のコミット済み記録」の索引である。M9〜M16 期（旧再構成トラック）の記録は、寸法の正本である M16-02 と、比較サイクルの前提として個別に指名されたもの以外は対象に入らない。旧トラック期の結果文書（`documents` の対象外だけで143ファイル）、構造化ゲート JSON（`docs/m10-07-results/final-gates.json` 等）、撮影記録はいずれも対象外で、これは設計上の線引きである
- リポジトリにコミットされていないものは対象にしない。scorer の実行時 JSON、比較サイクルの出力 `comparison.json`、撮影パッケージ実物（`capture-data/`、git 管理外）がこれにあたる。それらの内容は README への転記や別単位の実物確認で記録されている
- 判定の定義そのものは結果記録ではないため対象にしない。ルーブリック定義ファイルの表行（`gate_records` の観点）、configs の検証プロトコル（`dimensions` の観点）がこれにあたる
- 置き場所が系列外の文書は対象にしない。`docs/m17-fitcheck`（4件）、`docs/design`（2件）、`docs/` 直下の単独ファイル（69件）がこれにあたる
- 実装側の写しや消費側は対象にしない。モデルスクリプト内の寸法定数（`dimensions` の観点）、`m17_poc/build_model.py`（PoC 記録）・`render_views.py`（消費側）等（`model_scripts` の観点）がこれにあたる
- 本文中の判定文（例: `docs/m17-10-results/` の「Gate: PASS.」のような表行でない記述）は `gate_records` に載らない。表に書かれたゲート行の索引であり、ゲート判定の全量ではない

## まとめ

- 全6セクションとも、決まり方（パターン／固定ファイル／glob／表行抽出）が生成器に明示されており、範囲内の取りこぼしは `structured_gate_records` の同ファイル内の部分的未抽出を除いてなかった
- 対象外は「M17 期・コミット済み・結果記録」という3つの前提による線引きで一貫している。範囲を広げる場合は生成器の変更が要り、本整理には含めない
- 索引のドリフト検出は CI に組み込み済み（R15）で、対象ファイルの追加・変更は再生成との差分で検出される。本記録の追加でも索引は再生成され、`documents` は増える
