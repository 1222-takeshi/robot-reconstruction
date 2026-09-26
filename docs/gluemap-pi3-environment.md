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

使用した prefix は `/home/mtake/envs/gluemap-0.1.0-cpu` で、micromamba の
専用 prefix とした。`pip install -e` はこの prefix 内だけに行い、repository
や M3 の `.venv-m3-02` にはインストールしていない。

主要な固定値は manifest に記録している。upstream の editable build は
`pygluemap` C++ extension を含めて完了した。

## Smoke validation

以下は成功した。

```text
python -c 'import torch, gluemap, pygluemap, pycolmap'
gluemap-demo --help
```

確認値:

- Python `3.11.16`
- PyTorch `2.4.1` CPU build
- pycolmap `4.0.4`
- `pygluemap` import 成功
- `gluemap-demo --help` exit code `0`

このホストでは `torch.cuda.is_available() == False` であり、CUDA-enabled
conda transaction は `__cuda` 不在で解決できなかった。そのため checkpoint
取得、画像 smoke reconstruction、全 125 枚の reconstruction、GPU VRAM 測定は
実施していない。今回の成果は環境の isolated install/import/CLI smoke に限定
され、候補 geometry の品質や M4 の reconstruction 成功を意味しない。

raw Capture A/B、M3 sparse artifacts、その他の入力データは読書きしていない。
次工程で GPU が利用可能な環境を確認できた場合に限り、少数画像の smoke
reconstruction を別 Issue として実施する。
