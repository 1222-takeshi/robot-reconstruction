# M17-25 selection JSON のMac実生成確認（2026-12-21）

Mac の system python3 で `scripts/m17_compare/list_frames.py` を実行して selection JSON を実生成し、選択フレーム・候補数・最小方位分離が記録済み値（`docs/m17-08-results/`）と一致するか照合した記録。R31（`docs/m17-22-results/`）で未実施だった実生成の確認である。レンダリング・IoU判定は含まない。新しい値や判定は入れていない。

## 実行方法

```bash
/usr/bin/python3 scripts/m17_compare/list_frames.py \
  --package capture-data/b4a417d5-b249-44e9-9ae6-8ed232281ff7.rrcapture \
  --repo-root . --select 3 --out /tmp/selection-mac.json
```

- 入力は Mac 上のリポジトリ内 `capture-data/` にある Capture A パッケージと、アライメント既定値 `docs/m16-01-results/result.json`（`run_cycle.sh` の第1ステップと同じ呼び出し形）
- 出力はリポジトリ外（`/tmp`）へ生成し、リポジトリ内のファイルは一切変更していない
- 実行環境は Mac の system python3（3.9.6）。生成段の依存は純stdlibのみで、追加の環境用意はしていない

## 結果

記録済み値と全て一致した（記録側の丸めの範囲内）。

| 項目 | 記録値 (M17-08) | Mac 実生成 |
| --- | ---: | ---: |
| フレーム総数 | 420 | 420 |
| 候補数 | 258 | 258 |
| 選択フレーム | #120・#65・#93 | #120・#65・#93 |
| #120 | front-right、方位 −60°、仰角 30°、距離 0.35 m | front-right、方位 −60°、仰角 30°、距離 0.35 m |
| #65 | rear-left、方位 +119°、仰角 42°、距離 0.36 m | rear-left、方位 +119°、仰角 42°、距離 0.363 m |
| #93 | rear-right、方位 −151°、仰角 43°、距離 0.34 m | rear-right、方位 −151°、仰角 43°、距離 0.336 m |
| 最小方位分離 | 90.4° | 90.37° |

- 生成段に DGX 固有の前提（パス・EGL・venv）はなく、Mac の system python3 だけで実生成まで通ることを確認した。R29記録の残作業のうち、selection 生成に関する前提はこれで解消した
- 生成ファイルの SHA-256 は `b1b21d79aaa72e07…` で、`docs/m17-08-results/` に記録された DGX 実行時の `selection.json` のハッシュ `93c8c943bf5409c2…` とは一致しなかった。記録済みの要約値（上表）は全て一致しているため、差は JSON のバイト表現の環境差（Python の版差による浮動小数点の書き出し等）によるものと見られるが、内訳の切り分けは行っていない。バイト一致が必要な用途では、この環境差があることを前提にする

## 未充足・残作業

- 後段（`photo_mask.py`・`compare.py`）は numpy を要し、Mac の system python3 には numpy がないため、比較サイクル全体の Mac 実走には引き続きホスト Python 環境の用意が要る（環境変更のため本確認の対象外。R29残作業1のまま）
- `render_views.py` の Mac 実走と、版差をまたぐ IoU の照合は未実施（R29残作業2・4のまま）
