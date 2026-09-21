# main-front controlled partition 診断（M3-02U）

Issue #55 は、既存の fixed-seed controlled baseline を読み取り専用で診断する。mapper 実行、動画フレーム抽出、selection/SIFT/matcher/camera/mapper 設定の変更、global SfM、dense 出力生成は行わない。

解析対象は `results/colmap/main-front/deterministic-v1/run-1/` の canonical 120画像・seed `20260921`・exhaustive matching・incremental mapper・`SIMPLE_RADIAL`・session-shared intrinsics である。run 2 でも同じ構造 membership を独立に確認済みである。モデル directory 番号を意味的に扱わず、membership の時系列範囲で early/later を決める。

```bash
.venv-m3-02/bin/python -m scripts.analyze_colmap_partition_support \
  --database results/colmap/main-front/deterministic-v1/run-1/database.db \
  --selection configs/selections/main-front-v1.json \
  --models results/colmap/main-front/deterministic-v1/run-1/sparse/0 results/colmap/main-front/deterministic-v1/run-1/sparse/1 \
  --output results/colmap/main-front/deterministic-v1/partition-support-run-1-final.json
```

スクリプトは SQLite read-only URI で DB を開き、ignored JSON のみを書き出す。DB画像が canonical keep set と一致すること、指定2モデルが重複しないことを検証し、時間範囲が分離できない場合は early/later を推測せず fail-fast する。

## Controlled partition

early 29-image model の完全 membership は `frame_000001`--`000027`、`000029`、`000036` である。時刻は連続した 2.0--15.0 s と、16.0 s、19.5 s である。later 73-image model の完全 membership は、連続した全 selected `frame_000045`--`000117`、24.0--60.0 s である。frame 28 と 30 は canonical keep frame ではない。

未登録 canonical image 18枚は、完全に `frame_000031`--`000035`（17.0--19.0 s）、`000037`--`000044`（20.0--23.5 s）、`000118`--`000122`（60.5--62.5 s）である。中央の未登録区間は early model の `frame_000036`（19.5 s）だけで中断される。

## 実際の partition frontier

early の最後の登録は frame 25（14.0 s）、26（14.5 s）、27（15.0 s）、29（16.0 s）、36（19.5 s）である。later の最初の登録は frame 45（24.0 s）、46（24.5 s）、47（25.0 s）、48（25.5 s）、49（26.0 s）である。

両 model の時間範囲は重ならない。最後の early registration（19.5 s）から最初の later registration（24.0 s）までの gap は 4.5 s で、その間の canonical unregistered frame は 37--44（20.0--23.5 s）である。前の未登録 31--35 も含む広い failed central region は 17.0--23.5 s である。early frame 36 の次は unregistered frame 37、later frame 45 の前は unregistered frame 44 のため、canonical の隣接 pair が early から later へ直接跨ぐ箇所はない。

## Issue #53 の再解釈

controlled frame 29（16.0 s）は early 29-image model に属する。frame 31（17.0 s）は未登録であり、later 73-image model には属さない。従って Issue #53 の 16.9 s candidate は early model と unregistered image の間に位置し、controlled 29/73 partition を跨いでいなかった。Issue #53 は唯一欠落した 16.0--17.0 s 隣接仮説の検証として有効であり、本診断はその構造的な意味を限定する後続の精密化である。

## Verified graph と 3D support

direct な geometrically verified early-model--later-model edge は **0本**である。そのため direct edge の inlier / temporal-span 統計値はなく、直接 cross-model matched keypoint の 3D support もない。verified graph の endpoint relation 別集計は以下である。

| endpoint relation | verified edge数 |
| --- | ---: |
| early--early | 118 |
| later--later | 667 |
| early--unregistered | 3 |
| later--unregistered | 28 |
| unregistered--unregistered | 28 |
| early--later | 0 |

実際の frontier は unregistered image を介する。下表の configuration は全て `3` で、最終列は登録済み endpoint で既存 Point3D に結び付く verified matched keypoint 数である。

| relation | verified edge | inliers | 登録側 Point3D association |
| --- | --- | ---: | ---: |
| early--unregistered | 36（19.5 s）↔ 35（19.0 s） | 88 | 4 |
| early--unregistered | 36（19.5 s）↔ 37（20.0 s） | 26 | 3 |
| early--unregistered | 36（19.5 s）↔ 38（20.5 s） | 21 | 0 |
| later--unregistered | 43（23.0 s）↔ 45（24.0 s） | 28 | 8 |
| later--unregistered | 44（23.5 s）↔ 45（24.0 s） | 48 | 19 |
| later--unregistered | 44（23.5 s）↔ 46（24.5 s） | 15 | 5 |

ignored JSON には、unregistered image に接続する全 verified edge、その configuration、登録側 support を保存する。unregistered frame 同士には verified chain（例: 38--39 は 280 inliers）があるが、登録されていないため Point3D association はない。

Point3D ID と座標系は sparse model ごとに独立している。two-view match から cross-model Point3D identity を導くことはできないため、それらの ID を加算・同一視してはならない。本診断の測定可能な proxy は、上記のモデル内 Point2D-to-Point3D association である。direct early--later pair はなく、境界隣接 pair は片側だけで 0--19 association、unregistered 側は 0 である。これは既存 partition を横断して画像を登録する二側 2D--3D / track support としては不足している。

## Diagnosis と次の方向

**Diagnosis B**: unregistered 19.0--23.5 s chain を経由した pairwise verified geometry はあるが、actual early/later partition を横断する SfM-usable 2D--3D / track support は弱い。direct cross-partition edge の証拠ではなく、1モデル化のために mapper tuning を行う根拠でもない。

推奨する次の実験方向は1つだけである。#41 configuration を維持し、actual 19.5--24.0 s frontier に限定した controlled source-video resampling を行い、early/later の登録済み領域へ二側 track support を増やす候補だけを測定・選択する。本 Issue では実行していない。

## Validation

canonical selection、controlled baseline 出力、Issue #53 出力、raw video/data、prepared image は変更していない。analysis output は `results/` 配下で ignored であり、新たな reconstruction artifact は生成していない。
