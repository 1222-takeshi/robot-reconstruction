# M17-79 docs 直下の単独ファイル69件の内訳棚卸し（2026-12-22）

R85（`docs/m17-75-results/`）で資産索引 documents セクションの対象外として数えた `docs/` 直下の単独ファイル69件について、種類・役割の内訳を読み取り専用で棚卸しし、対象外の線引きの実態を記録したもの。索引・生成器・コードの変更は含まない。

## 実行方法

- Mac のクローンで `docs/` 直下の通常ファイルを列挙し（69件、合計 478,172 バイト）、ファイル名の接頭辞と役割で分類した。内訳は Markdown 58件・JSON 11件
- 分類はファイル名と既存記録（R52・R85 の棚卸し）に基づく読み取り専用の確認であり、ファイルの内容・配置は変更していない

## 内訳

| 分類 | 件数 | 内訳 |
| --- | ---: | --- |
| 資産索引そのもの | 1 | `m17-asset-index.json`（索引の生成出力であり、documents セクションの対象ではない） |
| 横断ドキュメント | 11 | `README.ja.md`、`roadmap.md`、`development-workflow.md`、`evaluation-metrics.md`、`evaluation-measurement-checklist.md`、`frame-quality-analysis.md`、`fusion-mesh-export-scaffold.md`、`gluemap-pi3-environment.md`、`iphone-capture.md`、`video-frame-extraction.md`、`visual-review.md`（運用・評価・手順の横断文書） |
| COLMAP 系の実験記録 | 23 | `colmap-main-front-*` 21件と `colmap-setup.md`、`colmap-sparse-baseline.md`（旧トラック期の単一テーマ実験記録） |
| MapAnything 系の実験記録 | 7 | `mapanything-*` 7件（旧トラック期の単一テーマ実験記録） |
| M9 系の記録 | 5 | `m9-04-*`（検証の provenance・結果、回顧結果。Markdown 3件・JSON 2件） |
| M10 系の記録 | 17 | `m10-*`（基準・契約・provenance・試行の認可／結果／レビュー等の JSON 群。Markdown 9件・JSON 8件） |
| M11 系の記録 | 2 | `m11-01-provenance.md`、`m11-02-provenance.md` |
| M12 系の記録 | 2 | `m12-01-physical-measurement-request.md`、`m12-02-physical-measurement-request.md`（実測依頼の記録） |
| M16 系の記録 | 1 | `m16-01-fusion-import-check.md` |
| 合計 | 69 | Markdown 58件・JSON 11件 |

## 所見

- 69件はすべて、(1) 資産索引そのもの、(2) リポジトリ全体で参照される横断ドキュメント、(3) M17 以前の単一テーマの実験・provenance・依頼記録のいずれかであり、M17 期の結果ディレクトリ形式の記録は含まれていない
- 生成器 `scripts/m17_index/generate_index.py` の DOCUMENT_PATTERNS は結果ディレクトリ単位の記録を対象とする設計であり、docs 直下の単独ファイルを documents セクションの対象外とする線引きは現行実態と合っている。対象外であることは記録の欠落ではなく、棚卸しの対象区分の違いである
- M9〜M16 系の単独ファイル群（計27件）は旧トラック期の記録であり、R52・R85 で対象外とした旧トラック期ディレクトリ群（計143件）と合わせて、旧トラック期の記録は索引の対象範囲外として一貫している

## 未充足・残作業

- DGX Blender 4.0.2 での確認が要る残件（`wm.stl_export`／フォールバック分岐）は DGX 解禁待ちのまま
