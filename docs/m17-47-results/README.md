# M17-47 photo_mask.py のMac実走（形A）（2026-12-21）

R50 で設計した最小構成と受入条件案に基づき、`scripts/m17_compare/photo_mask.py` を Mac（MacBook Pro）で実走した記録。環境の作成・インストールは行わず、R54 で確認済みの既存 Homebrew python3.11（numpy 2.4.2・Pillow 12.2.0）を使った（形A）。出力はリポジトリ外（`~/m17compare-runs/`）へ置いた。

## 実行形

- 実行環境: `/opt/homebrew/bin/python3.11`
- 入力: Capture A パッケージ（リポジトリ内 `capture-data/`）、アライメント `docs/m16-01-results/result.json`、bbox.json は R39（base）・R42（full）の Mac レンダリング出力のコピー
- フレーム #120・#65・#93 をバリアントごとに3回ずつ起動し、`--out-dir` はレンダリング出力と同じディレクトリ（R58 の compare.py がそのまま使える集約形）

## 結果

- 全6実行が終了コード0で、`PHOTO_MASK_DONE frame=<番号> robot_px=<値> valid_px=<値>` を出力した
- robot_px / valid_px（両バリアント共通）: #120 = 4894 / 41820、#65 = 4021 / 39601、#93 = 4281 / 28785
- base と full で値が一致した。マスクは bbox と margin のみに依存し、両バリアントの bbox の差（Z 最大のみ）が有効深度点の分布に影響しなかったためである

## 受入条件案（R50）との照合

1. 終了コード0と `PHOTO_MASK_DONE`: 一致
2. フレームごとの5点の出力（`_photo_mask.npy`・`_valid_mask.npy`・`_photo_mask.png`・`_photo.png`・`_photo_mask_stats.json`）: 全て生成
3. マスク寸法 256×192、stats の `grid` = [256, 192]、`margin_mm` = 20.0: 一致
4. stats の `valid_depth_px` と、深度の有効条件（confidence ≥ 1、有限、0.05 m < depth < 2.0 m）から独立に再計算した値: 3フレームとも完全一致（41820 / 39601 / 28785）。`_valid_mask.npy` の合計とも一致
5. bbox のバリアント明記: 本記録の実行は base・full 両方の bbox で実施し、上記のとおり結果は同一だった

## 残作業

- なし（本単位分）。次段 compare.py の Mac 実走は R51 の設計に基づく別単位（M17-48）
