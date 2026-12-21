# M17-70 m17_poc/build_model.py の再生成バイト一致の記録取り直し（2026-12-22）

PoC 保管コード `scripts/m17_poc/build_model.py` について、R69 の一時読み替え方式での再生成バイト一致を、条件を明記して取り直した記録。維持モデル側は base（R64）・base_v2（R68）でバイト一致、top（R67）で不一致だったため、保管コードの挙動は未確認だった。保管コード自体・モデル・評価定義の変更は含まない。

## 書き出し条件（明記）

- Blender: Mac Blender 4.2.9 LTS（`~/Applications/Blender.app`）
- 対象コード: 保管コードのリポジトリ外一時コピー。読み替えは1か所のみ（`main()` 内の STL 書き出し、324行目）で、R33 の読み替え表どおり `bpy.ops.export_mesh.stl` を `bpy.ops.wm.stl_export` へ読み替えた（R69 と同一）。保管コード自体は変更していない
- 起動形は `--background --python-exit-code 1`、引数は `--out-dir` のみ（既定寸法）。出力はリポジトリ外（`~/m17-r80/run1/`・`~/m17-r80/run2/`）へ2回分けて生成

## 結果

- 2回とも終了コード0で完走し、生成物6点（`model.stl`・`model.obj`・`model.mtl`・3視点 PNG）が全て生成された
- `EXTRACTED_JSON` の11値は2回とも同一で、`docs/m17-07-results/` の記録値（L1 を含む全9ラン共通の値）と全て完全一致した（差0.0）。両端ギャップが基準値比 +0.25（44.55 / 94.55）なのは従来記録どおりの閉合差配分である

| 項目 | 記録値 | Mac 4.2.9（一時読み替え、2回とも） |
| --- | ---: | ---: |
| tire_diameter_mm | 67.2 | 67.2 |
| tire_width_mm | 24.6 | 24.6 |
| overall_width_mm | 151.8 | 151.8 |
| plate_width_mm | 99.3 | 99.3 |
| plate_length_mm | 206.3 | 206.3 |
| plate_end_to_tire_rear_mm | 44.55 | 44.55 |
| plate_end_to_tire_front_mm | 94.55 | 94.55 |
| hub_face_spacing_mm | 151.0 | 151.0 |
| hub_diameter_mm | 52.0 | 52.0 |
| plate_top_above_axle_mm | 13.2 | 13.2 |
| tire_centre_spacing_mm | 127.2 | 127.2 |

## ハッシュ（2回分）

| ファイル | バイト数 | SHA-256（run1） | SHA-256（run2） | 照合 |
| --- | ---: | --- | --- | --- |
| model.stl | 270,084 | `ed8022cb299cfdd0e518b1e13d2506c84d350120dd398018e530a1034d1d201d` | 同左 | 一致 |
| model.obj | 202,713 | `6ed74ea2473ab345dffcabc3663162dea4b4050ff9e92c79fd48fcbb8454b6a7` | 同左 | 一致 |
| model.mtl | 789 | `96d2369507ba73b4e1f4eb18892e46714e507172e0a5d37cb8afd88144d92d74` | 同左 | 一致 |
| view_iso.png | 210,911 | `2017b5e7b5cf84448cf7dbf07e6b4a87c466afbaa382fa729e36dee266762787` | `2317721f39e88b58aad8beb0398c46a8f70126905aab083f544a6661aa7c79c2` | 不一致 |
| view_top.png | 220,557 | `e4ce77647b0540325509e09aad3f086726403be4b773e4cfe4320ce6be0a2a0a` | `b3cf63dc88ce7747c949b03111bac5ab42f0f17a52de0895a775f3acd770df7a` | 不一致 |
| view_side.png | 165,294 | `b3af6942f6c3201ce21e74e559bacecaf84adebbb29c3f42648024efebbc19fd` | `ad3ad5be8283b80f1b1a07c7c058a3ef49f6215a38d49240774319284d20aa8a` | 不一致 |

- メッシュ系3点（STL・OBJ・MTL）は2回でバイト一致した。`model.stl` と `model.obj` のハッシュは、R69 の単発実走で参考値として記録した値とも一致しており、一時読み替え方式での生成は3回の実走を通じて安定している
- PNG 3点はサイズ同一・バイト不一致だったため内訳を確認した: 3点すべてで画素は完全一致（差のある画素数 0、最大チャンネル差 0、平均絶対差 0）し、IDAT チャンクも一致した。異なっていたのは tEXt チャンクの `Date`（実行日時。run1 は 2026/12/22 03:27:29、run2 は 03:27:30）のみで、render_views の PNG（R76・R78）と同じ切り分け結果である

## 結論

- 保管コードは、一時読み替えという条件のもとで、メッシュ生成物については Mac 内でバイト再現する。PNG はメタデータ（実行日時）のみが差であり、画素内容は再現する
- これで再生成バイト一致の記録は、維持モデル base・base_v2（バイト一致）、top（不一致・内訳未確認）、mount（メッシュ系一致・PNG 不一致）、保管コード（メッシュ系一致・PNG はメタデータのみ差）まで揃った。残る未確認は top のバイト差の内訳のみ

## 未充足・残作業

- 保管コード自体の移行は行っていない（R61 の対象外判断のまま）。Mac で `main()` を通すには本記録の一時読み替えが引き続き要る
- DGX Blender 4.0.2 での `wm.stl_export` の動作確認は DGX 解禁待ち（R61・R65 の残置と同一件）
