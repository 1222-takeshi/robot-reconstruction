# M10-07 RGB-only COLMAP — provenance / protocol

## 目的

古典的SIFT SfM + PatchMatch MVSを凍結M10 baselineと比較し、learned familyの
失敗がfamily固有かRGB-only input regimeに関係するかを調べる。旧M3の継続ではない。

## Environment / source

WSL2 / Ubuntu24.04 / RTX4070SUPER12GB。既存stock executableを変更せず再使用。
COLMAP4.0.1、official commit `17cb850372452b8a662ab26173c390ee612a970d`。
Binary `/home/mtake/.local/opt/colmap-4.0.1/install/bin/colmap` SHA-256:
`28ae03c391f83a1043c830f05cbff7c9421f43d90621be502b5e389cca1975dd`。
Clean source `/home/mtake/.local/src/colmap-4.0.1`、official origin確認済み。
Build cache `/home/mtake/.local/build/colmap-4.0.1/CMakeCache.txt` SHA-256:
`ec152c31e239792a2cc029faf851d4d527fe780d423cc2c471af610952d7ec40`。
Release / CUDA ON / SM89、nvcc12.6.85。lddでmissing libraryなし。
Python adapter/testsは既存`.venv-m10`、新規package installやCOLMAP upgradeなし。

Source refs（全て上記pinned commit）:

- `src/colmap/exe/feature.cc`, `feature/sift.cc`: SIFT GPU / matching。
- `sensor/models.h`, `scene/image_reader.cc`: SIMPLE_RADIAL / unknown focal初期化。
- `exe/sfm.cc`, `sfm/incremental_pipeline.cc`: mapperとnative internal trials。
- `scene/reconstruction_io.cc`, `geometry/rigid3.h`: qvec scalar-first / w2c。
- `util/version.cc`, `scene/database_sqlite.cc`: schema version4000100、rigs/frames。
- `mvs/patch_match_options.h`, `mvs/patch_match.cc`, `mvs/fusion.h`: dense defaults。
- Official [tutorial](https://colmap.github.io/tutorial.html) /
  [output format](https://colmap.github.io/format.html)。

## Protocol / input

Precommit `fe4be23`、protocol SHA-256
`e59ca70f116343fc8339724ee877e01e6d8e5396ce8e2613bb2f2e8fd1c3f58b`。
Canonical input処理前に凍結。全790枚のRGBが1920×1440、EXIF nested IFDを含め
焦点距離なし。Shared SIMPLE_RADIAL、standard unknown focal2304、center960/720、
radial0から開始。ARKit intrinsics/poses/depthは一切入力しない。

Tier根拠はfrozen membershipとangular/viewpoint coverage。時間gapを幾何品質の
根拠にはしない。Exhaustiveは全2016 pairsを処理しtemporal adjacencyやloop retrieval
による選択を導入しない。旧M3 settings/results/geometryは選択根拠にしない。
SIFT/mapper/denseはpinned defaults＋明示seed0/thread1/GPU0/cache4GiBのみ。
Cache変更は15GiB WSL RAMでの固定resource policy。画像resize/robot crop/maskなし。
Mapperのnative initialization trialsやlocal/global BAは標準algorithmの一部。
追加mapper seed search、外部retry、sensor BAやmanual編集ではない。

## Operational preflight / eligibility

Synthetic画像だけでGPU SIFT、matcher、mapper startup、PatchMatchをexerciseする。
Synthetic planar mapperのno-model exit1は公式terminal diagnosticを確認して記録し、
環境異常と混同しない。Canonical mapperにこの例外は適用しない。
実画像preflightは64A/B feature extraction/matchingのみで、geometryを生成・閲覧せず、
品質metricsやrendersも作らない。TIMEOUTのみ32→16 fallback、安全性/OOM/ERRORはSTOP。
Canonicalは新規DB/stagesの4実行で、preflight出力を再利用しない。

登録率90%とcentres SVD ratioはdense eligibilityの最低必要条件であり、geometryの
十分条件や品質保証ではない。全singular values、RMS scene scale、pairwise baseline
をdiagnosticとして保存する。Image membership、DB camera初期値、schemaも検証する。

## Reproducibility / geometry

Deterministicと呼ぶのはprotocol-level inputs/commandsであり、GPU bitwise determinism
は主張しない。Driver/GPU UUIDを各実行で記録し、凍結numerical toleranceを適用。
比較用camera-centre similarityはprimary/rerunだけのdiagnosticで、native modelを変えない。
RGB-only scaleはARBITRARY_SCALE / CANDIDATE_LOCAL。Native w2cを逆変換してc2wにし、
camera axesのみM10 conventionへ変換。World geometryはflip/rebase/scale-fitしない。
M10 evaluator/ROI/baseline/Gatesは不変。B L0 overcoverage/historical Gate4 caveat保持。

## Interpretation / artifact safety

64 viewsになった場合、32-view learned lanesとの差にはview-count confoundingがある。
Familyだけの因果的優位とは断言しない。M10は同じcapture/contractとsame-tier baseline比較。
COLMAP本体はBSD licenseだがcompiled dependenciesの製品配布license確認は別軸。
DB/native models/dense maps/fused clouds/RGB/rendersはGit管理外に保存。
研究の成否と実験実行の成否を区別し、失敗もimmutable evidenceとして保持する。
