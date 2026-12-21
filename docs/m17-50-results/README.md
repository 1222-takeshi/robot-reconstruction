# M17-50 Macサイクルの再現確認（2回目実走）（2026-12-22）

R59 と同じ構成で `scripts/m17_compare/run_all_variants.sh` を Mac（MacBook Pro）で2回目実走し、1回目（R59、`~/m17compare-runs/all-variants/`）との再現性を照合した記録。環境変数の差し替えのみで、スクリプト・環境の変更はしていない。

## 実行形

- `M17COMPARE_PY` = `/opt/homebrew/bin/python3.11`（既存 Homebrew、numpy 2.4.2・Pillow 12.2.0）
- `M17COMPARE_BLENDER` = Mac Blender 4.2.9 LTS のバイナリ直接指し
- 入力: Capture A パッケージ（リポジトリ内 `capture-data/`）
- 出力はリポジトリ外（`~/m17compare-runs/all-variants-run2/`）

## 結果

- base・full 両バリアントともサイクル全体が完走し、`ALL_VARIANTS_DONE` で終了コード0。経路は両バリアントとも `egl` = default（surfaceless フォールバック不発）、`nvidia-smi` 不在は警告のみで継続
- IoU サマリは1回目と同一: base 平均 0.6919 / judged 0.8802、full 平均 0.6833 / judged 0.8747
- フレームごとの IoU・judged IoU も全て1回目と同一（base 0.6910/0.7242/0.6606・judged 0.8008/0.9327/0.9070、full 0.6793/0.7154/0.6551・judged 0.7919/0.9239/0.9084）

## ハッシュ照合

- base の comparison.json の SHA-256 は1回目・2回目とも `cb3d84ba5a0257b94a063b69586e9bc0562bc98afc5a876f558c392865816114` でバイト単位で一致（DGX 記録値とも一致）
- full の comparison.json の SHA-256 は1回目・2回目とも `b84c75a71cc588e3d659fc46c59e028caf538ce9f3f6644bec367186b416c0c1` でバイト単位で一致
- 中間生成物（selection.json・bbox.json・render_log.json）も両バリアントとも1回目とバイト一致

## 結論

- Mac 上の比較サイクルは再実行しても同一の comparison.json をバイト単位で再現することを確認した
- 過去サイクルの実物 comparison.json 再検証（DGX 保管分）は従来どおり保留で、本記録とは別である
