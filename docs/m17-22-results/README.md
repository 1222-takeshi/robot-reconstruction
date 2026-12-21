# M17-22 selection JSON生成経路の読み取り棚卸し（2026-12-21）

比較サイクルのレンダリング段 `scripts/m17_compare/render_views.py` の入力である selection JSON が、どの入力からどう生成されるか、Macで生成可能かを読み取り専用で洗い出した記録。環境変更・実生成は行っていない。新しい値や判定は入れていない。R29（`docs/m17-20-results/`）の残作業2（`M17COMPARE_BLENDER` 差し替え確認）の前提整理にあたる。

## 生成経路

selection JSON を生成するのは `scripts/m17_compare/list_frames.py` で、ホスト側Pythonで動く段である。`run_cycle.sh` の第1ステップが次の形で呼ぶ。

```bash
"$PY" "$CMP/list_frames.py" --package "$PKG" --repo-root "$REPO" \
    --select 3 --out "$OUT/selection.json"
```

- 入力1: `.rrcapture` パッケージの `frames.jsonl`（各フレームの `frame_index`、`tracking.state`、`camera_intrinsics`、rgb／depth_smoothed のサイズ）
- 入力2: アライメント。既定ではリポジトリ内の `docs/m16-01-results/result.json`（`--alignment` で差し替え可）
- 処理: `alignment.py` で各フレームのカメラ姿勢をロボット座標系へ変換し、`compare_logic.view_geometry` で距離・方位・仰角・look angle を出し、`CANDIDATE_RULES`（tracking state が normal、距離 0.20〜0.70 m、仰角 5〜70°、look angle 25°以下）で候補を絞り、`compare_logic.select_views` の greedy farthest-azimuth で `--select` 件を選ぶ。各選択フレームに `selection_rationale` が付く
- 出力: `package`（パッケージ名）、`frames_total`、`candidate_rules`、`candidates`（候補数）、`achieved_min_azimuth_sep_deg`、`selected`（姿勢・内部パラメータ・幾何・理由）のJSON。これを `render_views.py` が `--selection` で読み、`selected` の各フレームについてレンダリングする

`compare.py` は selection の生成には入らない。消費側で、`--selection` を読み、`render_log.json` のモデルバリアント照合とフレーム対応付けに使う。

## 依存とMacでの状況

| 項目 | 内容 | Macでの状況 |
| --- | --- | --- |
| `list_frames.py`・`alignment.py`・`compare_logic.py` の依存 | いずれも純stdlib（`argparse`・`json`・`math`・`os`・`sys`）。numpy・Pillowは不要 | Macの system python3（3.9.6）で `list_frames` の import が通ることを読み取り確認した |
| 撮影パッケージ | Capture A／B の `.rrcapture` | リポジトリの `capture-data/` と `~/Downloads/` に存在する（R25記録どおり） |
| アライメント既定パス | `docs/m16-01-results/result.json` | リポジトリ内にあり、追加の用意は不要 |
| DGX前提の記述 | 生成経路にDGX固有パス・EGL・絶対パスの前提はない | 該当なし |

## 未充足・切り分け

- selection JSON の生成段そのものには、依存・入力の面で未充足は見当たらなかった。ただし本棚卸しは読み取りのみで、Macでの実生成は未実施（実生成はサイクル実走の一部として扱う）
- 後段は別で、`photo_mask.py` と `compare.py` は numpy と Pillow を要する。Macの system python3 には Pillow（11.3.0）はあるが numpy がないため、サイクル全体のMac実走には引き続き numpy・Pillow 入りのホストPython環境の用意が要る（環境変更のため本棚卸しの対象外。R29残作業1のまま）
- `render_views.py` 側の前提はR29記録どおりで変更なし
