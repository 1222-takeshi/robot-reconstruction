# M17-18 Mac側Blender実行可能性の読み取り調査（2026-12-21）

Mac（MacBook Pro）側で比較サイクル（`scripts/m17_compare/run_cycle.sh`）を回すために必要な条件を、読み取り専用で調査した記録。導入・インストール・環境変更は行っていない。新しい値や判定は入れていない。

## 確認した事実

| 項目 | 状況 |
| --- | --- |
| Blender本体 | `~/Applications/Blender.app` に Blender 4.2.9 LTS が存在する（2026-12-08時点の「MacにBlenderなし」から変化） |
| Blenderヘッドレス実行 | `--background --factory-startup --python-expr` で `bpy` の読み込みと版数取得が成功した |
| 撮影パッケージ | Capture A（`b4a417d5-….rrcapture`）と Capture B（`423dca5c-….rrcapture`）が `~/Downloads/` とリポジトリの `capture-data/` に存在する |
| Python実行環境 | `~/m17compare/venv` は存在しない。システム `python3`（3.9.6）とHomebrewの各Pythonには `numpy` が入っていない |
| Blender起動ラッパー | `run_cycle.sh` の既定値 `~/rr185-run/run-blender.sh`（DGX側ラッパー）はMacに存在しない |
| GPU確認 | `run_all_variants.sh` のGPU空き確認は `nvidia-smi` 前提で、Macには無い（スクリプトは警告のみで継続する仕様） |

## 実行要件との突合

`run_cycle.sh` は環境変数 `M17COMPARE_PY`（既定 `~/m17compare/venv/bin/python`）と `M17COMPARE_BLENDER`（既定 `~/rr185-run/run-blender.sh`）で実行経路を差し替えられる。比較スクリプト群の依存は `numpy` と Pillow（`PIL`）で、`bpy`・`mathutils`・`bmesh` はBlender内蔵Python側で使う。

| 必要条件 | 充足状況 |
| --- | --- |
| Blenderヘッドレス実行 | 充足（4.2.9 LTS、動作確認済み） |
| 撮影パッケージ（Capture A） | 充足（Mac上に存在） |
| `numpy`・Pillow入りのPython | 未充足（venv未作成。作成とインストールは環境変更のため本調査の対象外） |
| `M17COMPARE_BLENDER` の指し先 | 未充足（Blender.app内の実行ファイルを直接指すのが候補だが未検証） |

## 未確認点

- DGX側は Blender 4.0.2（ユーザー空間導入）で、Macは 4.2.9 LTS と版が異なる。版差・プラットフォーム差をまたいでレンダリング結果とIoUが従来記録（R10・R12）と一致するかは未確認で、実走による照合が要る。
- surfacelessフォールバック（R21）はEGL前提の経路で、macOS（Metal）では該当しない。Mac側で同種の描画失敗が起きるかは未確認。
- `M17COMPARE_BLENDER` にBlender.appの実行ファイルを直接指定した場合に、`render_views.py` がそのまま動くかは未確認。

## DGXでないとできない分の切り分け（更新）

- 比較サイクル自体の入力（撮影パッケージ・モデルスクリプト・整列データ）はMac側に揃っており、サイクル実行そのものはDGX必須ではない見込み。残る前提は上記のPython環境の用意と、版差をまたぐ再現性の実走照合である。
- 過去サイクルの実物 `comparison.json` はDGX側に保管されており、その再検証だけはDGX側ファイルが要る（R22で記録済み。本調査でも変更なし）。
