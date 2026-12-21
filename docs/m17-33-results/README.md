# M17-33 photo_mask.py・compare.py のMac実行前提の読み取り棚卸し（2026-12-21）

比較サイクル後段（写真マスク生成 `photo_mask.py` と比較 `compare.py`）を Mac で実走させる前提を、コードの読み取りとこの Mac の実環境の確認で洗い出した記録。R29（render_views 前提）・R31（selection 生成経路）の後続で、後段だけを対象にする。環境変更・実走は含まない。モデル・評価定義の変更は含まない。

## photo_mask.py の前提

| 区分 | 内容 |
| --- | --- |
| 実行環境 | ホスト Python（Blender 内ではない）。冒頭で `numpy` と `Pillow`（`PIL`）を import する。同ディレクトリの `alignment.py` は標準ライブラリのみ（`json`・`math`・`os`） |
| 引数 | `--package`・`--frame`（1フレームずつの実行）・`--alignment`・`--bbox`・`--margin-mm`（既定 20.0）・`--out-dir` |
| パッケージからの読み取り | `.rrcapture` パッケージをディレクトリのまま開き、`frames.jsonl` から対象フレームのレコードを探し、そのフレームの `depth_smoothed` 平面ファイル・`confidence_smoothed` 平面ファイル・RGB 画像ファイルを読む。抽出・変換の段はなく、パッケージ一式がディレクトリとして存在すればよい |
| アライメント | `--alignment` に `docs/m16-01-results/result.json`（リポジトリ内、M16-01 記録の `origin_world_m`・`axes_world`）を渡す |
| Blender 段からの受け渡し | `--bbox` に `render_views.py` が出力した `bbox.json` が必須。マスクはモデルの形状ではなくこの bbox（margin で膨張）だけで決まる |
| 出力 | フレームごとに `{stem}_photo_mask.npy`・`{stem}_valid_mask.npy`・`{stem}_photo_mask.png`・`{stem}_photo.png`（深度グリッド 256×192 へ縮小した写真）・`{stem}_photo_mask_stats.json`。標準出力に `PHOTO_MASK_DONE` |

## compare.py の前提

| 区分 | 内容 |
| --- | --- |
| 実行環境 | ホスト Python。冒頭の import は標準ライブラリと `compare_logic.py`（`math` のみ）のみで、`numpy`・`Pillow` は関数内で遅れて import される。実質的には両方とも必要 |
| 引数 | `--dir`（サイクル出力ディレクトリ）・`--selection`・`--model-variant` |
| 事前検査 | `--dir` の `render_log.json` を読み、全エントリの `model_variant` が指定と一致しない場合は、再レンダリングを促すエラーで停止する |
| 入力（同一ディレクトリ内） | フレームごとに `{stem}_render_all.png`・`{stem}_render_id.png`（render_views の出力）、`{stem}_photo_mask.npy`・`{stem}_valid_mask.npy`・`{stem}_photo.png`（photo_mask の出力）。`bbox.json` は compare.py 自体は読まない（bbox は photo_mask 段でのみ使う） |
| 出力 | `--dir` 直下に `comparison.json` と、フレームごとに `{stem}_overlay.png`。標準出力にフレームごとの `COMPARE` 行と `COMPARE_DONE` |

## Mac での充足状況

| 前提 | 状況 |
| --- | --- |
| Capture A パッケージ | 充足。Mac 上の `capture-data/` にあり、R35・R39・R42 で実際に使った |
| アライメント（`docs/m16-01-results/result.json`） | 充足。リポジトリ内にある |
| selection JSON・bbox.json・レンダリング出力 | 充足。R35（selection 実生成）・R39（base レンダリング）・R42（full レンダリング）で Mac 生成済み。後段はこれらを同じ出力ディレクトリに集めれば受け渡せる |
| ホスト Python の Pillow | 充足。system python3（3.9.6）に Pillow 11.3.0 がある |
| ホスト Python の numpy | **未充足**。system python3 に numpy がない（本棚卸しで import を試行して確認）。`run_cycle.sh` の既定の `M17COMPARE_PY`（`~/m17compare/venv/bin/python`）もこの Mac には存在しない |
| ラッパー経由の実行 | `run_cycle.sh` を使う場合は `M17COMPARE_PY`・`M17COMPARE_BLENDER` の差し替え手順が R32（`scripts/m17_compare/README.md`）で文書化済み。後段だけなら両スクリプトを直接呼ぶ形でもよい |

## 整理

- 後段の Mac 実走を止めている前提は、numpy を持つホスト Python 環境の用意**だけ**である。入力ファイル・パッケージ・アライメント・Blender 段との受け渡しは全て Mac 側で充足済み、または生成済みである
- 環境の用意（venv 作成・インストール）は環境変更になるため本棚卸しには含めない。実走は環境が用意された後の別単位になる
- 後段まで通した場合の出力 `comparison.json` が、DGX 実行時の記録値（全体 IoU 等）と一致するかは、版差・環境差をまたぐ再現性として未確認のままである
