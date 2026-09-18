# COLMAP sparse SfM baseline（M3-02）

COLMAP 4.0.1（commit `17cb850`、CUDA 有効）で、選択 manifest の `keep` だけを
セッションごとに独立した database と sparse 出力へ投入した。dense reconstruction は実行しない。

## 再実行

`scripts/run_colmap_sparse.py` は manifest を `frame_selection_manifest.validate()` で検証し、
`keep` フレームのみを元ファイル名の symlink として `selected-images/` に materialize する。
出力ディレクトリが既にある場合は失敗するため、既存結果を上書きしない。

```bash
export COLMAP_PREFIX="$HOME/.local/opt/colmap-4.0.1"
python -m scripts.run_colmap_sparse \
  --session-dir datasets/prepared/main-front/photogrammetry-v1 \
  --selection configs/selections/main-front-v1.json \
  --result-dir results/colmap/main-front/sparse-v1 \
  --colmap "$COLMAP_PREFIX/install/bin/colmap"

python -m scripts.run_colmap_sparse \
  --session-dir datasets/prepared/backside/photogrammetry-v1 \
  --selection configs/selections/backside-v1.json \
  --result-dir results/colmap/backside/sparse-v1 \
  --colmap "$COLMAP_PREFIX/install/bin/colmap"
```

各実行は GPU SIFT feature extraction、GPU SIFT exhaustive matching、`mapper`、
`model_analyzer`、PLY export を順に行う。`run-summary.json`（ignore 対象）に実行コマンド、
秒単位の各 runtime、staged file の SHA-256 を残す。COLMAP 4.0.1 の CLI help で確認した
オプションだけを使用した。

カメラ方針は両セッション共通である。各セッションは単一 iPhone 動画からの画像で、EXIF
intrinsics は準備工程で除去されているため、初期推定として共有 `SIMPLE_RADIAL` camera を
使う。mapper は focal length と radial distortion parameter を refine し、principal point は
固定する。既知の校正値は指定していない。

## 入力整合性

- main-front: `main-front-v1.json` の 120 keep / 2 reject。staging は 120 files。
- backside: `backside-v1.json` の 39 keep / 1 reject。staging は 39 files。
- staging は symlink だけで、reject は含まれない。実行後に manifest と symlink target を
  再検証した。
- 実行前に記録した staged source SHA-256 と実行後の prepared image SHA-256 は、両セッションで
  全件一致した。`git diff -- datasets/prepared` も空である。
- `results/colmap/main-front/sparse-v1/` と
  `results/colmap/backside/sparse-v1/` は別 database / 別 selected-images / 別 sparse output であり、
  `results/**` により Git ignore される。

## 実験結果

実行環境: WSL2 Ubuntu 24.04、NVIDIA GeForce RTX 4070 SUPER（12,282 MiB）、CUDA toolkit 12.6.3。
時間は `run_colmap_sparse.py` が測定した wall-clock seconds である。`total` は staging、
feature extraction、matching、mapper、model analysis、PLY export、実行後入力 hash 検証を含む。
`core_sparse_pipeline` は feature extraction、matching、mapper の合計を別記する。

### main-front

- 選択入力: 120 images（`IMG_2077.MOV`）
- matching: GPU SIFT + exhaustive matcher
- models: 3。モデル別の登録数は 29、56、31。
- 登録画像: モデル横断のユニーク画像数 96/120（80.0%）。20 images がモデル間で重複登録している。
  単一の一貫したモデルにはならず、最大モデルは 56/120（46.7%）。
- camera: 各モデル 1 camera、`SIMPLE_RADIAL`、セッション内共有
- model 0: 29 images、4,767 points、17,370 observations、mean track length 3.643801、
  mean reprojection error 1.070946 px
- model 1: 56 images、4,490 points、14,529 observations、mean track length 3.235857、
  mean reprojection error 1.090851 px
- model 2: 31 images、6,044 points、21,984 observations、mean track length 3.637326、
  mean reprojection error 1.122347 px
- runtime: feature extraction 13.969 s、matching 68.620 s、mapper 42.991 s、
  core sparse pipeline 125.580 s、total 126.241 s
- local results: `results/colmap/main-front/sparse-v1/`
- local PLY: `results/colmap/main-front/sparse-v1/sparse/{0,1,2}/sparse.ply`

この既定 baseline では main-front は断片化している。reprojection error だけで健全とは結論づけず、
次の Issue で進めるには原因診断と、最小限で根拠ある変更を別途検討する必要がある。

### backside

- 選択入力／登録画像: 39/39（100.0%、`IMG_2078.MOV`）
- matching: GPU SIFT + exhaustive matcher
- models: 1
- sparse points / observations: 7,845 / 31,136
- mean track length: 3.968897
- mean reprojection error: 1.018589 px
- camera: 1、`SIMPLE_RADIAL`、セッション内共有
- runtime: feature extraction 5.717 s、matching 8.689 s、mapper 10.735 s、
  core sparse pipeline 25.142 s、total 25.406 s
- local results: `results/colmap/backside/sparse-v1/`
- local PLY: `results/colmap/backside/sparse-v1/sparse/0/sparse.ply`

backside はこの sparse SfM baseline で単一コンポーネントに全選択画像を登録した。実物形状の
完全性・寸法精度は、この sparse 実験だけでは検証していない。
