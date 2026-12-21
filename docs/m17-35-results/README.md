# M17-35 photo_mask.py のパッケージ読み取り範囲の実物確認（2026-12-21）

`photo_mask.py` が必要とする入力が、Mac 上の Capture A パッケージに実際に揃っていることを読み取り専用で確認した記録。R43（後段の Mac 実行前提の棚卸し）でコード読み取りから整理した読み取り範囲を、実物で突合する。マスク生成の実走は含まない（ホスト Python の numpy 環境が未充足のため、R43 の整理どおり）。環境変更・モデル・評価定義の変更は含まない。

## 確認対象と方法

- パッケージ: Capture A（セッション `b4a417d5-b249-44e9-9ae6-8ed232281ff7`、正立・420 フレーム）。Mac 上の `capture-data/` にディレクトリとして存在し、構成は `frames.jsonl`・`session.json`・`checksums.sha256`・`depth_raw/`・`depth_smoothed/`・`confidence_raw/`・`confidence_smoothed/`・`rgb/`
- 対象フレーム: 比較サイクルで選択される #120・#65・#93（R35 の selection 実生成で確定した3フレーム）
- 方法: `frames.jsonl`（全420レコード）を読み、対象フレームのレコードが持つ `depth_smoothed`・`confidence_smoothed`・`rgb` の各エントリ（パス・幅・高さ）について、実ファイルの存在とバイト数を突合した。RGB は Pillow で開いて実際の寸法も確認した。ファイル内容の変更は一切していない

## photo_mask.py が読むもの（R43 の再掲）

- `frames.jsonl` から対象フレームのレコードを引く（`frame_record`）
- `depth_smoothed` 平面を float32（`<f4`）として読み、エントリの幅×高さに reshape する（`load_plane`）
- `confidence_smoothed` 平面を uint8 として読み、同様に reshape する
- `rgb` 画像を開き、深度グリッド（256×192）へ縮小して出力する
- レコード内の `camera_intrinsics` と `camera_transform` も使う

## 実物確認の結果

| フレーム | 項目 | エントリ（パス・寸法） | 実ファイル | 判定 |
| --- | --- | --- | --- | --- |
| #120 | depth_smoothed | `depth_smoothed/000120.f32`・256×192 | 196,608 バイト | 一致（256×192×4 バイト＝float32 の必要量と完全一致） |
| #120 | confidence_smoothed | `confidence_smoothed/000120.u8`・256×192 | 49,152 バイト | 一致（256×192×1 バイト＝uint8 の必要量と完全一致） |
| #120 | rgb | `rgb/000120.jpg`・1920×1440 | 581,661 バイト、実寸 1920×1440 JPEG | 一致 |
| #65 | depth_smoothed | `depth_smoothed/000065.f32`・256×192 | 196,608 バイト | 一致 |
| #65 | confidence_smoothed | `confidence_smoothed/000065.u8`・256×192 | 49,152 バイト | 一致 |
| #65 | rgb | `rgb/000065.jpg`・1920×1440 | 601,350 バイト、実寸 1920×1440 JPEG | 一致 |
| #93 | depth_smoothed | `depth_smoothed/000093.f32`・256×192 | 196,608 バイト | 一致 |
| #93 | confidence_smoothed | `confidence_smoothed/000093.u8`・256×192 | 49,152 バイト | 一致 |
| #93 | rgb | `rgb/000093.jpg`・1920×1440 | 644,008 バイト、実寸 1920×1440 JPEG | 一致 |

- 3フレームともレコードに `camera_intrinsics` と `camera_transform` が含まれていた
- 平面ファイルのバイト数が reshape の必要量と過不足なく一致するため、`load_plane` の読み取りで寸法不足・過剰は起きない

## 整理

- photo_mask.py が必要とする入力は、対象3フレーム分すべて Mac 上のパッケージに揃っていることを実物で確認した。入力側の不足はない
- Mac で後段（photo_mask・compare）を実走させるうえで残る未充足は、R43 で確定したとおり numpy を持つホスト Python 環境の用意のみである。環境の用意は環境変更になるため本確認には含めない
