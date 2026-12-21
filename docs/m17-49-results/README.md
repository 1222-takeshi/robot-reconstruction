# M17-49 run_all_variants.sh のMac実走（サイクル全体の通し確認）（2026-12-21）

R32 の Mac 起動手順・R46 の前提棚卸し・R54 の形Aに基づき、`scripts/m17_compare/run_all_variants.sh` を Mac（MacBook Pro）で実走した記録。環境変数の差し替えのみで、スクリプト・環境の変更はしていない。

## 実行形

- `M17COMPARE_PY` = `/opt/homebrew/bin/python3.11`（既存 Homebrew、numpy 2.4.2・Pillow 12.2.0）
- `M17COMPARE_BLENDER` = Mac Blender 4.2.9 LTS のバイナリ直接指し
- 出力はリポジトリ外（`~/m17compare-runs/all-variants/`）

## 結果

- base・full 両バリアントともサイクル全体（selection 生成 → レンダリング → 写真マスク → 比較）が完走し、`ALL_VARIANTS_DONE` で終了コード0
- selection は両バリアントとも #120・#65・#93（R35 の記録と一致）
- IoU サマリ: base 平均 0.6919 / judged 0.8802、full 平均 0.6833 / judged 0.8747。フレームごとの値は M17-48 の実走値と同一で、DGX 記録値とも一致する
- 経路は両バリアントとも `egl` = default（surfaceless フォールバックは発動せず。macOS では不発で害がないという R46 の見立てどおり、通常経路で完走した）
- `nvidia-smi` 不在は警告のみで継続した（R46 の棚卸しどおり）

## 結論

- 比較サイクル全体が Mac だけで通ることを確認した。R53 で「唯一の未充足」とされた numpy 環境は、既存の Homebrew python3.11 で充足していたため、環境の作成なしに実走できた
- 過去サイクルの実物 comparison.json 再検証（DGX 保管分）は従来どおり保留で、本記録とは別である
