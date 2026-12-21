# M17-40 photo_mask.py のMac実走に向けた最小構成の読み取り設計（2026-12-21）

`scripts/m17_compare/photo_mask.py` を Mac（MacBook Pro）で実走させるための最小構成を、コードと既存記録の読み取りだけで具体化した設計記録。R38（render_views 版）の同型で、R43（後段前提の棚卸し）・R45（パッケージ入力の実物確認）・R39・R42（レンダリング実走）の後続。本記録は実走・環境変更を含まない。実走単位の受入条件案までを整理する。

## photo_mask.py の直接入力

| 入力 | 形 | Mac での充足状況 |
| --- | --- | --- |
| 実行環境 | ホスト Python＋`numpy`＋`Pillow`（`PIL`）。同ディレクトリの `alignment.py` は標準ライブラリのみ | **未充足は numpy のみ**。system python3（3.9.6）に Pillow 11.3.0 はあるが numpy がなく、`~/m17compare/venv` も不在（R43 記録） |
| `--package` | Capture A パッケージのディレクトリ（`.rrcapture` をディレクトリのまま開く） | 充足。Mac 上にあり、対象3フレームの入力（`frames.jsonl` レコード・`depth_smoothed` 256×192 float32・`confidence_smoothed` 256×192 uint8・RGB 1920×1440 JPEG）は R45 で実物確認済み |
| `--frame` | フレーム番号。1回の起動で1フレームのみ | 対象は選択フレーム #120・#65・#93 の3回起動になる |
| `--alignment` | `docs/m16-01-results/result.json`（リポジトリ内） | 充足 |
| `--bbox` | `render_views.py` の出力 `bbox.json` | 充足。R39（base）・R42（full）で Mac 生成済み。マスクはモデル形状ではなくこの bbox（`--margin-mm` 既定 20.0 で膨張）だけで決まる |
| `--out-dir` | 書き出し先ディレクトリ | リポジトリ外を指定すればリポジトリは無変更。レンダリング出力と同じディレクトリに集めると後段 `compare.py` がそのまま使える |

## 最小抽出の要否

- photo_mask.py はパッケージをディレクトリのまま読み、対象フレームのレコードが指す平面ファイルと RGB だけを開く。抽出・変換の段はないため、**パッケージからの最小抽出は不要**で、パッケージディレクトリそのものが最小入力になる（R45 で読み取り範囲を確認済み）
- selection JSON は photo_mask.py 自体は読まない。フレーム番号は起動引数で渡すため、実走単位では R35 で Mac 生成した selection JSON から対象フレーム番号を取り出して渡す形になる

## 起動形（最小構成）

ラッパー（`run_cycle.sh`）を介さず、numpy を持つホスト Python でスクリプトを直接呼ぶ形が最小になる（環境が用意された場合の形であり、本設計では環境を用意しない）。

```bash
<NUMPYを持つPython> scripts/m17_compare/photo_mask.py \
  --package <Capture A パッケージのディレクトリ> \
  --frame 120 \
  --alignment docs/m16-01-results/result.json \
  --bbox <レンダリング出力ディレクトリ>/bbox.json \
  --out-dir <レンダリング出力と同じディレクトリ>
```

- フレームごとに `--frame` を変えて3回実行する（`run_cycle.sh` の後段ループと同じ形）
- `run_cycle.sh` 経由の場合は `M17COMPARE_PY` の差し替えで同じ段に到達できるが、サイクル全体は前段（selection・レンダリング）も再実行するため、後段だけの実走単位では直接実行が最小になる

## 実走単位の受入条件案

将来の実走単位では、次を全て満たすことを受入条件とする案とする（本設計では未実施）。

1. 対象3フレーム（#120・#65・#93）の各実行が終了コード0で、標準出力に `PHOTO_MASK_DONE frame=<番号> robot_px=<値> valid_px=<値>` が出る
2. 出力先にフレームごとに `{stem}_photo_mask.npy`・`{stem}_valid_mask.npy`・`{stem}_photo_mask.png`・`{stem}_photo.png`・`{stem}_photo_mask_stats.json` の5点が生成される
3. マスク類の寸法が深度グリッド 256×192 と一致し、stats JSON の `grid` が `[256, 192]`、`margin_mm` が 20.0 を記録する
4. stats JSON の `valid_depth_px` が、深度の有効条件（confidence ≥ 1、0.05 m < depth < 2.0 m）から独立に再計算した値と一致する
5. base・full どちらの bbox を使ったかを記録に明記する（マスクは bbox と margin のみに依存し、モデル形状には依存しない）

IoU の照合（`compare.py` まで通した全体一致）は次段を含む別単位とし、本実走単位の受入には含めない。DGX 実行時の stats 値（`robot_px` 等）のフレーム単位の記録はリポジトリ内にないため、値そのものの DGX 記録との照合は受入条件に含めず、再計算による自己整合（条件4）で担保する。

## 未充足・残作業

- 未充足は numpy を持つホスト Python 環境の用意**だけ**である。入力・パッケージ・アライメント・bbox の受け渡しは全て Mac 側で充足済み、または生成済みである
- 環境の用意（venv 作成・インストール）は環境変更になるため本設計には含めない。実走は環境が用意された後の別単位になる
- photo_mask.py の Mac 実走そのものは未実施（本設計の対象外）。版差・環境差をまたぐマスク出力の一致は未確認のままである
