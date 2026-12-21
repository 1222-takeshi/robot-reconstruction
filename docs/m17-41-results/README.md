# M17-41 compare.py のMac実走に向けた最小構成の読み取り設計（2026-12-21）

比較サイクル最終段 `scripts/m17_compare/compare.py` を Mac（MacBook Pro）で実走させるための最小構成を、コードと既存記録の読み取りだけで具体化した設計記録。R38（render_views 版）・R50（photo_mask 版）と同型で、R43（後段前提の棚卸し）の後続。本記録は実走・環境変更を含まない。実走単位の受入条件案までを整理する。

## compare.py の直接入力

| 入力 | 形 | Mac での充足状況 |
| --- | --- | --- |
| 実行環境 | ホスト Python＋`numpy`＋`Pillow`（`PIL`）。同ディレクトリの `compare_logic.py` は標準ライブラリ（`math`）のみ。`numpy`・`Pillow` は関数内で遅れて import されるが実質的には両方とも必要 | **未充足は numpy のみ**。system python3（3.9.6）に Pillow 11.3.0 はあるが numpy がなく、`~/m17compare/venv` も不在（R43 記録） |
| `--dir` | サイクル出力ディレクトリ（下記の全ファイルを同一ディレクトリに集約したもの） | レンダリング出力は R39（base）・R42（full）で Mac 生成済み。マスク出力は photo_mask.py の Mac 実走が未実施のため未生成（R50 設計済み） |
| `--selection` | selection JSON（`selected` リストの各要素の `frame_index` だけを読む） | 充足。R35 で Mac 生成し、選択フレーム #120・#65・#93 が記録と一致することを確認済み。パッケージは読まない |
| `--model-variant` | `base`（既定）または `full`。部品集合は `compare_logic.MODEL_VARIANTS` で決まる | レンダリングに使ったバリアントと一致させる必要がある（下記の render_log 検査） |

`--dir` 内に必要なファイル（フレームごとに `stem = frame_{番号:06d}`）:

| ファイル | 生成段 |
| --- | --- |
| `{stem}_render_all.png`・`{stem}_render_id.png` | render_views.py（R39・R42 で Mac 実走済み） |
| `{stem}_photo_mask.npy`・`{stem}_valid_mask.npy`・`{stem}_photo.png` | photo_mask.py（Mac 実走は未実施、R50 で設計済み） |
| `render_log.json` | render_views.py |

- `bbox.json` は compare.py 自体は読まない（bbox は photo_mask 段でのみ使う、R43 記録）
- `render_log.json` の検査（`check_render_log`）: 空でないリストで、全エントリの `model_variant` が `--model-variant` と一致しない場合、再レンダリングを促すエラーで終了する。旧形式・不一致のログでは比較に進めない

## 集約の形（最小構成）

- `run_cycle.sh` は全段を単一の出力ディレクトリへ書く設計であり、compare.py の前提もその集約形である。段別に実走する Mac 構成では、**photo_mask.py の `--out-dir` をレンダリング出力と同じディレクトリに指定する**（R50 の起動形どおり）ことで、追加の集約・コピー段なしに compare.py の入力が揃う
- selection JSON はディレクトリの外から `--selection` で渡す。R35 の Mac 生成物をそのまま使える

## 起動形（最小構成）

ラッパー（`run_cycle.sh`）を介さず、numpy を持つホスト Python でスクリプトを直接呼ぶ形が最小になる（環境が用意された場合の形であり、本設計では環境を用意しない）。

```bash
<NUMPYを持つPython> scripts/m17_compare/compare.py \
  --dir <レンダリング出力＋マスク出力を集約したディレクトリ> \
  --selection <selection JSON> \
  --model-variant base
```

- 出力は `--dir` 内の `comparison.json`（`model_variant` とフレームごとの `views`）と、フレームごとの `{stem}_overlay.png`
- 標準出力にはフレームごとの `COMPARE frame=<番号> IoU=<値> ...` 行と最後に `COMPARE_DONE` が出る
- `run_cycle.sh` 経由の場合は `M17COMPARE_PY` の差し替えで同じ段に到達できるが、サイクル全体を再実行するため、最終段だけの実走単位では直接実行が最小になる

## 実走単位の受入条件案

将来の実走単位では、次を全て満たすことを受入条件とする案とする（本設計では未実施）。

1. 終了コード0で、標準出力にフレーム #120・#65・#93 の `COMPARE` 行と `COMPARE_DONE` が出る
2. `comparison.json` が生成され、`model_variant` が指定バリアントと一致し、`views` が対象3フレーム分そろう
3. フレームごとの `{stem}_overlay.png` が3ファイル生成され、寸法が深度グリッド 256×192 と一致する
4. 全体 IoU と judged-only IoU が DGX 実行時の記録値と一致する。base は全体 `0.6910` / `0.7242` / `0.6606`、judged `0.8008` / `0.9327` / `0.9070`（`docs/m17-12-results/` の記録。`comparison.json` の SHA-256 `cb3d84ba5a0257b94a063b69586e9bc0562bc98afc5a876f558c392865816114` も同記録にある）。full は全体 `0.6793` / `0.7154` / `0.6551`（`docs/m17-13-results/` の記録）
5. 各フレームの `parts` にバリアントの部品集合がそろい、`defects` が生成される

条件4について: IoU は photo_mask 段の出力に依存するため、Mac でのマスク生成（R50 の実走単位）が先に完了していることが前提になる。値が記録と一致しない場合は、基準を変えず、段ごと（マスク／レンダリング／比較）に出力の差を切り分けて記録する。バイト単位の一致（ハッシュ）は環境差で変わり得るため受入条件には含めず、値の一致で担保する。

## 未充足・残作業

- 未充足は numpy を持つホスト Python 環境の用意**だけ**である。selection・レンダリング出力は Mac で生成済みで、マスク出力は環境が用意されれば R50 の設計で生成できる
- 残作業の順序: numpy 環境の用意（環境変更のため本設計には含めない）→ photo_mask.py の Mac 実走（R50 の受入条件案）→ compare.py の Mac 実走（本設計の受入条件案）
- compare.py の Mac 実走そのものは未実施（本設計の対象外）。過去サイクルの実物 comparison.json 再検証（DGX 保管分）は従来どおり保留で、本設計とは別である
