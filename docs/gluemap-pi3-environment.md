# M4 GLUEMAP / Pi3 environment

## 目的

M4 の代替再構成候補を評価する前に、GLUEMAP/Pi3 の upstream 版、依存条件、
ライセンス、環境分離方法を固定する。これにより、M3 の COLMAP 環境や raw
入力を変更せず、後続の小規模 smoke と再構成を再現可能な別環境で実施できる。

## Upstream provenance

- repository: `https://github.com/colmap/gluemap.git`
- tested commit: `adc9e4bb5f41014d3f7c157a879edc278588c829`
- GLUEMAP license: BSD-3-Clause
- required submodules: Pi3, SALAD, VGGSfM, Doppelgangers++, MapAnything
- exact commit and submodule pins: [`configs/gluemap-pi3-environment-v1.json`](../configs/gluemap-pi3-environment-v1.json)

upstream の `INSTALL.md` は Python 3.10 以上、C++17、Eigen、Ceres、METIS、
Boost、OpenMP を前提としている。一方、固定した upstream commit の
`pyproject.toml` は packaging の実効条件として Python `>=3.11` を宣言して
いるため、本環境は Python 3.11.16 を使用した。既知の構成として PyTorch
2.4.1 / torchvision 0.19.1 / CUDA 12.4 も示されている。デフォルトの Pi3 pipeline は Pi3、SALAD、VGGSfM tracker、
Doppelgangers++ の checkpoint を必要とする。

## Isolated environment

既存の CPU 参照環境は `/home/mtake/envs/gluemap-0.1.0-cpu` で、micromamba の
専用 prefix とした。GPU 検証ではこれを変更せず、別の
`/home/mtake/envs/gluemap-0.1.0-gpu` を作成した。GPU 環境の固定値は
[`configs/gluemap-pi3-gpu-environment-v1.json`](../configs/gluemap-pi3-gpu-environment-v1.json)
に記録している。

主要な固定値は manifest に記録している。upstream の editable build は
`pygluemap` C++ extension を含めて完了した。

## Environment validation

以下は成功した。

```text
python -c 'import torch, gluemap, pygluemap, pycolmap'
gluemap-demo --help
```

WSL GPU passthrough 修正後の新しい GPU 環境では次を確認した。

- PyTorch `2.4.1` CUDA build (`torch.version.cuda == 12.0`)
- conda `cuda-version` package `12.4`
- `torch.cuda.is_available() == True`
- NVIDIA GeForce RTX 4070 SUPER / `12,878,086,144` bytes
- `gluemap`, `pygluemap`, `pycolmap` import 成功
- `gluemap-demo --help` / `gluemap-benchmark --help` exit code `0`

GLUEMAP upstream の CUDA 12.4 参照構成に従い、conda-forge の
`pytorch-gpu=2.4.1` / `torchvision=0.19.1` を使用した。driver compatibility
表示の CUDA 13.2 に合わせて CUDA Toolkit をシステムへ追加していない。

## 7画像 GPU smoke の結果

Issue #98 で固定した7枚 (2, 12, 22, 32, 42, 52, 62秒) の一度だけの smoke
実行では、Pi3 の星形推論と SALAD retrieval/descriptor 計算まで到達した。
Pi3 checkpoint は revision
`ae722e7039287d0c8fde9f11f197f804f44b510c`、SHA-256
`33580e4702ac671558aedeab1148fd08118f7ce45bdbeb99f3e3cf340062875d`。SALAD
checkpoint の SHA-256 は
`6b3f1720954293e83da6966c5cfcfc6713200d7fefadcca76fc51aeb80b3cada`。実行中に
upstream が DINOv2 と ALIKED weights を自動取得した。各ファイルの SHA-256
は manifest に記録している。Doppelgangers++ checkpoint はライセンス情報が
確認できないため取得せず、precommitted smoke contract のとおりその判定を
skip した。

実行時間は 46.20 秒、測定された total GPU VRAM peak は 7315 MiB。生成物は
intermediate の `star_result.pth` と `salad_descriptors.pt` のみで、COLMAP
model / candidate geometry は出力されなかった。global similarity averaging
で `pygluemap.PairwiseDirectionError` の戻り型
`ceres::AutoDiffCostFunction<...>` が Python に変換できない TypeError となり
終了した。これは観測した例外の記録であり、根本原因を特定したものではない。
precommitted smoke は1回で終了し、再試行も全125枚実行も行っていない。

このため GLUEMAP は GPU environment と推論経路の一部までは確認できたが、
smoke reconstruction は失敗、M7 candidate なしである。M4 の有用性を評価
できる geometry はまだ生成されていない。raw Capture A/B、M3 sparse artifacts、
prepared inputs は変更していない。全 generated outputs は git-ignore 配下に
置いている。
