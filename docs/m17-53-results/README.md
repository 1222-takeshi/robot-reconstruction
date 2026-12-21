# M17-53 移行後コードでの比較サイクル再確認（2026-12-22）

R61 で STL 旧オペレーターを現行オペレーターへ移行した後のコードで、`scripts/m17_compare/run_all_variants.sh` を Mac（MacBook Pro）で実走し、R60 の記録値と照合した回帰確認の記録。環境変数の差し替えのみで、スクリプト・環境の変更はしていない。

## 実行形

- `M17COMPARE_PY` = `/opt/homebrew/bin/python3.11`（既存 Homebrew、numpy 2.4.2・Pillow 12.2.0）
- `M17COMPARE_BLENDER` = Mac Blender 4.2.9 LTS のバイナリ直接指し
- コードは R61 移行後の main（PR #338 マージ時点）
- 入力: Capture A パッケージ（`b4a417d5-b249-44e9-9ae6-8ed232281ff7.rrcapture`、420フレーム）
- 出力はリポジトリ外（`~/m17compare-runs/all-variants-run3/`）

## 結果

- base・full 両バリアントともサイクル全体が完走し、`ALL_VARIANTS_DONE` で終了コード0。経路は両バリアントとも `egl` = default（surfaceless フォールバック不発）、`nvidia-smi` 不在は警告のみで継続
- IoU サマリは R60 と同一: base 平均 0.6919 / judged 0.8802、full 平均 0.6833 / judged 0.8747
- フレームごとの IoU・judged IoU も全て R60 と同一（base 0.6910/0.7242/0.6606・judged 0.8008/0.9327/0.9070、full 0.6793/0.7154/0.6551・judged 0.7919/0.9239/0.9084）

## ハッシュ照合

- base の comparison.json の SHA-256 は `cb3d84ba5a0257b94a063b69586e9bc0562bc98afc5a876f558c392865816114` で、R59・R60 および DGX 記録値とバイト単位で一致
- full の comparison.json の SHA-256 は `b84c75a71cc588e3d659fc46c59e028caf538ce9f3f6644bec367186b416c0c1` で、R59・R60 とバイト単位で一致
- 中間生成物（selection.json・bbox.json・render_log.json）も両バリアントとも R60 とバイト一致

## 結論

- R61 の STL オペレーター移行後も、比較サイクルの結果は移行前と変わらないことを確認した（移行の回帰なし）。比較サイクルのレンダリング段は STL 書き出しを使わないため、これは想定どおりの結果であるが、実走で裏付けた
- 過去サイクルの実物 comparison.json 再検証（DGX 保管分）は従来どおり保留で、本記録とは別である
