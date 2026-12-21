# M17-36 run_all_variants.sh のMac実行前提の読み取り棚卸し（2026-12-21）

一括実行ラッパー `run_all_variants.sh`（と、それが呼ぶ `run_cycle.sh`）を Mac で動かす場合の前提を読み取り専用で洗い出し、DGX 前提がどこにあり、環境変数の差し替え等で Mac 側に吸収できる範囲を整理した記録。R32（run_cycle.sh の Mac 起動手順）・R43（後段の前提）の後続。実走・環境変更は含まない。スクリプトの変更も行わない。

## run_all_variants.sh 自体の前提

| 前提 | DGX 依存の有無 | Mac での扱い |
| --- | --- | --- |
| `nvidia-smi` による GPU 空きメモリ確認 | DGX（NVIDIA GPU）前提だが、スクリプト内では助言専用。不在・失敗の場合は警告を出して継続し、実行を止めない | 吸収済み。Mac には nvidia-smi がないが、警告のみで通過する（R32 で文書化済み）。対処は不要 |
| EGL フォールバック（失敗時に `EGL_PLATFORM=surfaceless` で1回再試行） | DGX の EGL 経路で起きる Blender の segfault（R10・R18）への対処で、Linux/EGL 固有 | macOS の Blender は EGL を使わないため、この環境変数は Mac では効かない。対象となる失敗様式自体が DGX 固有であり、Mac では「フォールバックが効かない」のではなく「フォールバックを要する失敗が起きる前提がない」。再試行が走っても同一コマンドの再実行になるだけで、害はない |
| サマリ表示の Python（`M17COMPARE_PY`、なければ `python3` へフォールバック） | 標準ライブラリの `json` のみで comparison.json を読む | 吸収済み。Mac の system python3 で足りる。ラッパー単体では venv を要求しない |
| out-dir のロック（`mkdir` による排他）と `trap` での解放 | なし（POSIX の範囲） | そのまま動作する |
| 既定の out-dir `~/m17compare/all-variants` | ホーム相対のみ | そのまま使える |
| シェル | `#!/bin/bash`。配列を使うが bash 3.2 で対応可能な範囲 | この Mac の bash は 3.2.57 で、スクリプトの構文はその範囲内 |

## run_cycle.sh 側の DGX 前提（ラッパーがそのまま引き継ぐ）

| 前提 | 内容 | Mac での吸収可否 |
| --- | --- | --- |
| `M17COMPARE_PY` の既定値 `~/m17compare/venv/bin/python` | DGX に用意した venv | 環境変数で差し替え可能。ただし差し替え先となる numpy・Pillow を持つホスト Python 環境が Mac にはまだ存在しない（R43 で確定した未充足そのもの） |
| `M17COMPARE_BLENDER` の既定値 `~/rr185-run/run-blender.sh` | DGX のユーザー空間 Blender 4.0.2 ラッパー | 環境変数で差し替え可能。差し替え先は Mac の `~/Applications/Blender.app` のバイナリで、R32 に手順があり、R39・R42 の render_views 実走で実際に使った |
| `readlink -f`（パッケージとリポジトリの絶対パス化） | GNU 前提に見えるが、この Mac では動作することを実地で確認した（解決済みパスが返る） | 対処不要 |
| アライメント `docs/m16-01-results/result.json` | リポジトリ内 | そのまま使える |

## 整理

- ラッパー（run_all_variants.sh）自体に、Mac 実行を止める DGX 前提はない。GPU 確認は警告のみ、サマリは system python3 で足り、EGL フォールバックは Mac では不発だが害もない
- 実質の DGX 前提は run_cycle.sh の既定値2点（venv と Blender ラッパー）に集約され、いずれも環境変数で差し替え可能である。Blender 側は差し替え先まで実証済み
- したがって一括実行を Mac で実走させるうえで残る未充足は、venv 側の差し替え先、すなわち numpy を持つホスト Python 環境の用意のみで、R43 の結論と一致する。環境の用意は環境変更になるため本棚卸しには含めない
