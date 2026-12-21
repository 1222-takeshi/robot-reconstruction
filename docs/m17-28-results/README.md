# M17-28 render_views.py のMac実走に向けた最小構成の読み取り設計（2026-12-21）

`scripts/m17_compare/render_views.py` を Mac（MacBook Pro）の Blender 4.2.9 LTS で実走させるための最小構成を、コードと既存記録の読み取りだけで具体化した設計記録。R29（前提棚卸し）・R31（selection生成経路）・R32（Mac起動手順）・R35（selection Mac実生成）の後続で、本記録は実走・環境変更を含まない。実走単位の受入条件案までを整理する。

## render_views.py の直接入力

| 入力 | 形 | Mac での充足状況 |
| --- | --- | --- |
| `--selection`（フレーム選択JSON） | ファイル1つ（約3 KB） | R35で Mac system python3 により実生成済み。生成に使った Capture A パッケージは Mac 上にある |
| `--base-script` | `scripts/m17_model/build_robot_base.py` | ライブラリ読み込み経路の動作は R28 で確認済み |
| `--top-script`（full時のみ） | `scripts/m17_model/build_robot_top.py` | ライブラリ読み込み経路の動作は R30 で確認済み |
| `--out-dir` | 書き出し先ディレクトリ | リポジトリ外を指定すればリポジトリは無変更 |
| 同ディレクトリの `alignment.py`・`compare_logic.py` | スクリプトが自身のディレクトリを `sys.path` へ追加して読む | 純stdlib＋Blender内蔵モジュールのみ（R29記録） |

## 最小抽出の要否

- **render_views.py 自体は `.rrcapture` パッケージを開かない。** 必要な視点情報（`camera_position_robot_m`・`camera_rotation_robot`・`camera_intrinsics`・`depth_size`・`rgb_size`）は全て selection JSON の `selected` 各要素に埋め込まれている（R35の生成物で実物確認した）
- したがってレンダリング段だけなら、Capture A パッケージ（426 MB）からの最小抽出は**不要**で、selection JSON 1ファイルが最小入力になる
- パッケージが要るのは前後の段だけである。前段の selection 生成（`list_frames.py`、R35で Mac 実生成済み）と、後段の写真マスク生成（`photo_mask.py`）で、後段は本設計の対象外

## 起動形（最小構成）

ラッパーを介さず Blender バイナリを直接指す形が最小になる（`M17COMPARE_BLENDER` の差し替え先と同じ）。

```bash
~/Applications/Blender.app/Contents/MacOS/Blender \
  --background --python-exit-code 1 \
  --python scripts/m17_compare/render_views.py -- \
  --selection <selection.json> \
  --base-script scripts/m17_model/build_robot_base.py \
  --out-dir <リポジトリ外の出力先> \
  --model-variant base
```

- レンダリングエンジンは Workbench で、コード内に EGL・GPU・DGX 固有パスへの依存はない（R29記録）。DGX で必要だった surfaceless フォールバックは EGL 前提のため macOS では不該当
- `run_cycle.sh` 経由の場合は `M17COMPARE_BLENDER` に上記バイナリ、`M17COMPARE_PY` にホスト Python を差し替える手順が R32 で文書化済みで、この Mac では `readlink -f` も動作することを本設計の読み取り時に確認した。ただしサイクル全体の実走には後段用のホスト Python 環境（numpy・Pillow）が引き続き要る

## 実走単位の受入条件案

将来の実走単位では、次を全て満たすことを受入条件とする案とする（本設計では未実施）。

1. 終了コード0で、標準出力に `RENDER_VIEWS_DONE variant=base views=3` が出る
2. 出力先に `frame_000120_render_all.png`・`frame_000120_render_id.png` など選択3フレーム×2種の PNG と、`bbox.json`・`render_log.json` が生成される
3. PNG の寸法が深度グリッド 256 × 192 と一致する
4. `bbox.json` の範囲がモデル生成スモーク（R28等）から得られる全体 bounds（X −103.15…103.15、Y −75.9…75.9、Z −33.6…33.6 mm を m 換算したもの）と一致する
5. `render_log.json` に3フレーム分の `lens_mm`・`shift_x`・`shift_y`・`pixel_aspect_y`・`scaled_intrinsics` が記録される

IoU の照合は後段（`photo_mask.py`・`compare.py`、numpy 必須）を含む別単位とし、本実走単位の受入には含めない。

## 未充足・残作業

- render_views.py の Mac 実走そのものは未実施（本設計の対象外）。上記の受入条件案は実走単位で初めて検証される
- 版差（DGX 4.0.2 と Mac 4.2.9）をまたぐレンダリング出力のバイト一致・IoU 再現性は未確認のまま
- サイクル全体（写真マスク＋比較まで）の Mac 実走にはホスト Python 環境の用意が要る（環境変更のため別途判断が要る）
