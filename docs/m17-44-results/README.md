# M17-44 photo_mask／compare のMac実走のための numpy 環境の用意手順の読み取り設計（2026-12-21）

比較サイクル後段（`scripts/m17_compare/photo_mask.py`・`compare.py`）の Mac 実走で唯一の未充足である「numpy を持つホスト Python 環境」について、用意の手順をコードと Mac 上の読み取り確認だけで具体化した設計記録。R43（後段前提の棚卸し）・R50（photo_mask 最小構成）・R51（compare 最小構成）・R53（段別充足状況の統合）の後続。本記録は環境の作成・インストールを含まない。用意そのものは環境変更になるため別単位とする。

## 必要なもの（依存の読み取り）

- `photo_mask.py` は冒頭で `numpy` と `Pillow`（`PIL`）を import する。同ディレクトリの `alignment.py` は標準ライブラリのみ
- `compare.py` は冒頭の import が標準ライブラリと `compare_logic.py`（`math` のみ）で、`numpy` は関数内で遅れて import されるが実質的には必要。Pillow は compare 本体では使わないが、同じ環境で photo_mask も動かすため両方そろえる
- 版の下限・上限をコード側で縛る指定はリポジトリ内にない（requirements ファイル等は存在しない）。DGX 側の実績は `~/m17compare/venv`（numpy + Pillow、`docs/m17-08-results/` の記録）で、具体的な版数はリポジトリに記録されていない

## Mac 上の候補の読み取り確認（2026-12-21、本設計での確認）

| 候補 | Python | numpy | Pillow | 備考 |
| --- | --- | --- | --- | --- |
| system python3（`/usr/bin/python3`） | 3.9.6 | なし（import で確認） | 11.3.0 あり | selection 生成（純 stdlib）はこれで実証済み（R35）。後段には numpy が足りない |
| Homebrew python3.11（`/opt/homebrew/bin/python3.11`） | 3.11 | **2.4.2 あり** | **12.2.0 あり** | import の読み取り確認のみで、後段スクリプトの実走はしていない。作成なしに使える唯一の候補 |
| Homebrew python3.10 | 3.10 | なし | 未確認 | 後段には追加インストールが要る |
| Homebrew python3.14／3.15 | 3.14／3.15 | 未確認 | なし（import で確認） | 後段には追加インストールが要る |
| Blender 4.2.9 内蔵 Python（`~/Applications/Blender.app` の Resources/4.2/python） | 3.11 | （未確認） | （未確認） | レンダリング段専用と位置づけ、ホスト段には使わない（R38 の設計どおり） |
| `~/m17compare/venv` | — | — | — | この Mac には存在しない（R43 記録どおり）。`run_cycle.sh` の既定の指し先 |

## 用意手順の設計

到達形は2つあり、どちらも `run_cycle.sh` の既定値と環境変数の仕組み（R32・R46）の範囲で吸収できる。

### 形A: 既存の Homebrew python3.11 をそのまま使う（作成なし）

1. `/opt/homebrew/bin/python3.11 -c "import numpy, PIL"` で import が通ることを確認する（本設計で確認済み）
2. 後段だけの実走単位では、その Python で `photo_mask.py`・`compare.py` を直接呼ぶ（R50・R51 の起動形の `<NUMPYを持つPython>` にこのパスを入れる）
3. `run_cycle.sh` 経由の場合は `M17COMPARE_PY=/opt/homebrew/bin/python3.11` と差し替える。あわせて `M17COMPARE_BLENDER` は Mac Blender のバイナリ直接指しにする（R32 の手順）
4. この形は環境の作成・インストールを伴わないため、環境変更の単位を挟まずに実走単位へ進める。ただし版（numpy 2.4.2・Pillow 12.2.0）が DGX 側 venv の版と一致するかは未確認であり、実走単位の受入では値の照合（R50 の自己整合、R51 の IoU 記録値との照合）で担保する

### 形B: 既定の置き場所に venv を作る（環境変更の別単位）

1. Python 本体は Homebrew python3.11 を使う。根拠: Mac 上で実績のある系統（Blender 4.2.9 内蔵も 3.11）で、system 3.9.6 より新しく、形A と同じ本体にそろえると切り分けが簡単になる
2. venv の置き場所は `~/m17compare/venv` とする。`run_cycle.sh` の既定 `M17COMPARE_PY`（`$HOME/m17compare/venv/bin/python`）がそのまま指すため、ラッパー経由では環境変数の差し替え自体が不要になる。DGX 側の配置とも同じ形になる
3. 入れるものは numpy と Pillow の2つ。版の考え方: まず形A で実績確認できた版（numpy 2.4.2・Pillow 12.2.0）にそろえ、実走単位の照合結果を見てから固定（pin）する。根拠のない新しい版へ上げることはしない
4. 作成後の確認は、venv の Python で `import numpy, PIL` が通ることと、`run_cycle.sh` を環境変数なしで起動した場合に後段がその Python で動くことの2点
5. この形の実施（venv 作成・インストール）は環境変更であるため、本設計には含めない。実施する場合は独立した単位として切り、実施内容と版を記録する

## 選び方

- 後段の Mac 実走を最小の手順で始めるなら形A（作成なし）。環境変更を挟まない分だけ早く、版の違いが問題になるかは R50・R51 の受入条件案の照合で判定できる
- ラッパー（`run_cycle.sh`・`run_all_variants.sh`）でサイクル全体を Mac で回す運用に寄せるなら形B（既定の置き場所への venv 作成）。環境変数の差し替えなしに既定の形で回る
- どちらを選んでも、実走単位の受入条件案（R50 の5項目、R51 の5項目）は変えない。版差が照合で問題になった場合は、基準を変えず、形B で版をそろえる方向に進める

## 未充足・残作業

- 本設計は手順の具体化までで、環境の作成・インストールと後段の実走は含まない。形A は作成なしに実走単位へ進める状態、形B は実施が環境変更の別単位になる
- Homebrew python3.11 の numpy 2.4.2・Pillow 12.2.0 で後段スクリプトが実際に動くかは未実走であり、本設計の読み取り確認は import までである
- DGX 側 venv の Python・numpy・Pillow の版数はリポジトリに記録がなく、版の完全一致は確認できない（DGX には接続しない）
