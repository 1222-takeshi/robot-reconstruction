# M17-38 資産索引 dimensions の対象範囲の読み取り棚卸し（2026-12-21）

資産索引（`docs/m17-asset-index.json`）の `dimensions` セクションが、生成器 `scripts/m17_index/generate_index.py` の `DIMENSION_LEDGERS` に固定された3ファイルだけを対象とする範囲の根拠と、寸法台帳にあたる他の記録が対象外に残っていないかを、コードとリポジトリ内記録の読み取りで洗い出した記録。R41（gate_records）・R44（structured_gate_records）・R47（captures）の棚卸し系列の後続。生成器の変更・値の変更は含まない。

## 現在の対象（3ファイル固定）

`DIMENSION_LEDGERS` は次の3ファイルを固定で列挙し、生成器は存在するファイルの JSON 全体をそのまま `dimensions` へ埋め込む（キー変換・値の加工なし）。

| ファイル | 内容 | 索引内のキー数 |
| --- | --- | --- |
| `docs/m16-02-results/reference-sketch.json` | M16-02 参照スケッチで使った実測寸法と冗長な実測の差 | 2 |
| `docs/m16-02-results/plate-height-measurement.json` | 板上面の高さの実測記録（46.8 mm の内訳） | 3 |
| `docs/m17-01-input-pack/blind-dimensions.json` | M17 入力パックのブラインド寸法（検証用に伏せた値） | 5 |

3ファイルはいずれも「実測寸法の正本」として作られた機械可読な台帳であり、M17 モデルの寸法根拠はこの3件に集約される（入力パック README の寸法表も出典としてこの範囲の実測を引く）。

## 範囲内の未抽出

- 索引の文書範囲（`DOCUMENT_PATTERNS`）内にある JSON は、この3台帳のほか `docs/m17-repro-222-results/comparison.json`（比較結果。structured_gate_records の対象）と索引自身だけで、寸法台帳にあたる JSON の取りこぼしはない
- `docs/m16-02-results/` 内の `reference-sketch.dxf` は同じ台帳の図面形であり、寸法値の正本は JSON 側にあるため別枠にしない。`docs/m17-01-input-pack/README.md` の寸法表は人手向けの表で、値の機械可読な正本は上記 JSON 群と M16-02 README の表に分かれるが、索引の `dimensions` は「JSON 台帳の埋め込み」に限定する設計である

## 対象外（設計上の線引き）

| 対象外 | 理由 |
| --- | --- |
| `docs/m12-01-results/ground-truth.json`・`docs/m12-02-results/ground-truth.json` 等の M9〜M16 期の寸法・真値 JSON | `DOCUMENT_PATTERNS` の範囲外。旧再構成トラックの検証用真値であり、M17 モデルの寸法台帳ではない |
| `configs/m12-01-dimensional-validation-v1.json`・`configs/m12-02-dimensional-validation-v2.json` 等の configs 配下 | 寸法検証のプロトコル（条件定義）であり、実測値の台帳ではない |
| モデルスクリプト内の寸法定数（`scripts/m17_model/*.py` の `[measured]` 等のタグ付き定数） | 台帳から導かれた実装側の写しであり、正本ではない。モデル側の未確認項目はチェックリスト生成（R5）の対象として別に扱われる |
| `docs/m17-01-input-pack/README.md` の寸法表（Markdown） | 上記のとおり人手向け表。機械可読な正本は JSON 側に置く設計で、表の値は3台帳と M16-02 の記録に出典を持つ |

## 整理

- `dimensions` の対象が3ファイル固定である根拠は、M17 の寸法根拠が「M16-02 の実測台帳2件＋入力パックのブラインド寸法1件」に集約されていることにある。範囲内に寸法台帳の取りこぼしはなく、対象外はいずれも真値・プロトコル・実装側の写しという役割の違いによる線引きである
- 新しい実測台帳が JSON で追加された場合は、`DIMENSION_LEDGERS` への追加が別単位として必要になる（本棚卸しでは生成器を変更しない）
