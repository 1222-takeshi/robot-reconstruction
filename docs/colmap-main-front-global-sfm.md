# main-front view graph / global SfM 診断（M3-02G）

M3-02 の baseline は変更しない。`two_view_geometries` を read-only URI で分析し、global実験は
`results/colmap/main-front/global-v1/` の database copy と新しい keep-only symlink staging だけを
使用した。feature extraction、matching、camera model、閾値、dense reconstruction は変更／実行しない。

## Verified view graph

`scripts/analyze_colmap_view_graph.py` は `two_view_geometries.rows > 0` だけをedgeとして使う。
raw match の有無ではない。完全な各component image name list と上位cross-model edge は、ignore対象の
`results/colmap/main-front/global-v1/view-graph-final-report.json` に保存した。このJSONにはモデルペアごとの共通画像名、
各側の固有画像名、96画像のregistered union、および24画像の未登録名と時刻を完全な配列として保存する。モデル間edgeは、共有画像どうしの
内部edgeを除外し、少なくとも一方が相手モデルに固有の画像であるものを数える。

| metric | result |
| --- | ---: |
| selected nodes | 120 |
| verified edges | 835 |
| connected components | 1 |
| component size | 120 |
| component temporal range | 2.0–62.5 s |
| isolated images | 0 |
| inlier minimum / median / mean / maximum | 15 / 37 / 144.057485 / 3,159 |

835 positive geometriesは config=3 の830件と config=6 の5件から成る。calibratorログの830 pairsは
この全835件と同一の集計ではないため、両者を同じedge countとして解釈しない。

唯一のcomponentは `configs/selections/main-front-v1.json` の全120 `keep` image names（reject 28, 30を除く）と
完全一致する。時間的な断絶はない。ただし original model 0–1 の直接edgeは、次の最低inlier数15の2本だけである。

- `frame_000002_t000002_500000.jpg` — `frame_000065_t000034_000000.jpg`: 15 inliers
- `frame_000003_t000003_000000.jpg` — `frame_000066_t000034_500000.jpg`: 15 inliers

model 0–2の直接verified edgeは0本である。一方 model 1–2は226本の実質的なcross-model edgeを持つ
（20共有画像だけの内部153 edgesを除外し、共有画像--片側固有画像を含む）。この226本のうち、両モデルで固有の
画像どうしを直接結ぶedgeは13本だけで、最大は
`frame_000103_t000053_000000.jpg` — `frame_000108_t000055_500000.jpg`（20 inliers）だった。
共有画像を介する接続を含めた226本の最強edgeは
`frame_000088_t000045_500000.jpg` — `frame_000087_t000045_000000.jpg`（404 inliers）だった。
よって graph は接続されているが、model 0側の接続は非常に弱い。global SfMを停止する「真に切断された
view graph」条件には該当しない。

baselineモデルのpairwise overlapは0--1=0、0--2=0、1--2=20画像である。0--1と0--2では各モデル全画像が
それぞれ固有（29/56、29/31画像）で、1--2ではmodel 1固有36、model 2固有11画像である。完全な画像名は上記
`view-graph-final-report.json` の `pairwise_model_overlaps` にあり、registered union=96画像、未登録は24画像である。
未登録時刻は17.0--23.5 s（13画像）、36.5 s、55.0 s、58.0--62.5 s（9画像）に集中する。

| model | camera model | focal px | principal point | radial |
| --- | --- | ---: | --- | ---: |
| 0 | SIMPLE_RADIAL | 3343.994182 | (1080, 1920) | 0.059741135 |
| 1 | SIMPLE_RADIAL | 4880.268189 | (1080, 1920) | -0.043811696 |
| 2 | SIMPLE_RADIAL | 3270.345190 | (1080, 1920) | 0.054631015 |

principal pointは一致する一方、model 1のfocal/radialはmodel 0/2と大きく異なる。これは独立最適化解の差であり、
ground truth calibrationではない。

## Calibration

COLMAP 4.0.1 `view_graph_calibrator -h` の既定値のまま、baseline DBのcopyに一度だけ実行した。

| stage | model | focal px | principal point | radial |
| --- | --- | ---: | --- | ---: |
| copied DB before | SIMPLE_RADIAL | 4608.000000 | (1080, 1920) | 0.000000 |
| after calibrator | SIMPLE_RADIAL | 3333.871132 | (1080, 1920) | 0.000000 |
| global mapper final | SIMPLE_RADIAL | 3260.038537 | (1080, 1920) | 0.017367896 |

calibrator の focal変化は -1274.128868 px（-27.65%）、radial変化は0だった。calibrator runtimeは9.48 s。
ログは830 pairsを処理し、133/830 two-view geometriesをinvalidとし、697 pairsのrelative poseを再推定した。
この処理後、model 0--1を結ぶ上記2本はともに `config=1`（DEGENERATE）、`rows=0` となった。
これは ground truth calibration ではなく、同一graphからの推定値である。

## Global SfM

`global_mapper` は calibrated copied DB、同じ120 keep images、既存features／verified matchesだけで一度実行した。
実行時はCOLMAP 4.0.1の既定 `--GlobalMapper.random_seed -1` を使用した（コマンドに明示指定はしていない）。
従って本実験の設定・保存済み出力は再利用できるが、bitwise同一の再実行を保証する固定seed実験ではない。このIssueでは
追加runをしないという制約に従い、実行済みの設定を変更していない。

- Outcome: **C** — 出力は1 modelだが、幾何的に弱く、baselineのmodel 0を全く回収していない。
- registered images: 52/120（43.3%）
- components: 1
- sparse points / observations: 7,584 / 28,252
- mean track length: 3.725211
- mean reprojection error: 0.000439 px
- final intrinsics: `SIMPLE_RADIAL`, focal 3260.038537 px, radial 0.017367896
- global mapper runtime: 9.74 s
- experiment runtime: 19.22 s（calibrator + global mapper）

global mapper は Ceres CUDA / cuDSS がないため、requested GPU bundle adjustment をCPU dense/sparse solverへ
fallbackしたという警告を出した。これはfeature extraction/matchingを再実行したことを意味しない。
PLYは生成したが、目視による形状妥当性や実寸精度の検証は本Issueでは実施していない。
出力52画像のoriginal model別の重なりは model 0=0/29、model 1=44/56、model 2=26/31（model 1--2には
baseline時点で20画像の重複がある）だった。

## Incremental vs global

| metric | incremental baseline | global calibrated |
| --- | ---: | ---: |
| unique registered images | 96/120 (80.0%) | 52/120 (43.3%) |
| models | 3 | 1 |
| largest/coherent model | 56 images | 52 images |
| points | model別 4,767 / 4,490 / 6,044 | 7,584 |
| reprojection error | 1.070946 / 1.090851 / 1.122347 px | 0.000439 px |
| focal solutions | 3343.994 / 4880.268 / 3270.345 px | 3260.039 px |

globalの単一モデル化と低いreprojection errorだけで「より良い」とは結論づけない。登録coverageは大きく低下し、
global geometryの目視・物理的妥当性も未検証である。raw verified graphは120画像で接続済みだったが、model 0の
接続は15 inlierの2本だけであり、calibration後には両方ともDEGENERATEになった。global mapperがmodel 0を1枚も
登録しなかったことから、この実験は「完全な初期graph切断」ではなく、model 0を支える検証接続が脆弱でcalibration後に
保持されないことを示す。incremental各modelの大きく異なるintrinsicsはself-calibration不安定性の手掛かりではあるが、
これを主因と断定する根拠にはならない。

## Reproduction

```bash
set -euo pipefail
COLMAP="$HOME/.local/opt/colmap-4.0.1/install/bin/colmap"
base=results/colmap/main-front/sparse-v1
out=results/colmap/main-front/global-v1

test ! -e "$out" || { echo "refusing to overwrite $out" >&2; exit 1; }
mkdir -p "$out"
sha256sum "$base/database.db" > "$out/original-database.sha256"
.venv-m3-02/bin/python - <<'PY'
from pathlib import Path
from scripts.run_colmap_sparse import materialize_selected_frames
materialize_selected_frames(
    Path("datasets/prepared/main-front/photogrammetry-v1"),
    Path("configs/selections/main-front-v1.json"),
    Path("results/colmap/main-front/global-v1/selected-images"),
)
PY
.venv-m3-02/bin/python -m scripts.analyze_colmap_view_graph \
  --database "$base/database.db" --selection configs/selections/main-front-v1.json \
  --models "$base/sparse/0" "$base/sparse/1" "$base/sparse/2" \
  --output "$out/view-graph.json"
cp --preserve=mode,timestamps "$base/database.db" "$out/database.db"
test "$(sha256sum "$base/database.db" | awk '{print $1}')" = \
  "$(sha256sum "$out/database.db" | awk '{print $1}')"
/usr/bin/time -f 'wall_seconds=%e' -o "$out/view-graph-calibrator-time.txt" \
  "$COLMAP" view_graph_calibrator --database_path "$out/database.db" \
  > "$out/view-graph-calibrator.log" 2>&1
mkdir "$out/sparse"
/usr/bin/time -f 'wall_seconds=%e' -o "$out/global-mapper-time.txt" \
  "$COLMAP" global_mapper --database_path "$out/database.db" \
  --image_path "$out/selected-images" --output_path "$out/sparse" \
  > "$out/global-mapper.log" 2>&1
"$COLMAP" model_analyzer --path "$out/sparse/0" > "$out/model-analyzer.txt" 2>&1
"$COLMAP" model_converter --input_path "$out/sparse/0" \
  --output_path "$out/global-sparse.ply" --output_type PLY > "$out/model-converter.log" 2>&1
sha256sum -c "$out/original-database.sha256"
```

Reproduction requires a fresh output path. It materializes `$out/selected-images` from `main-front-v1.json`
and does not reuse or write `sparse-v1`.

## Validation and artifacts

- `original-database.sha256` verified `sparse-v1/database.db` unchanged after the experiment. In addition,
  M3-02D's 41-file `original-baseline.sha256` verified all original regular baseline files unchanged.
- Original selected-images と global selected-images は、ともに manifest keep=120、reject=0、prepared source
  SHA-256一致、backside target=0 を `verify_staged_frames()` で確認した。
- global DB copyはcalibrationで変更された唯一のdatabaseで、`results/**` によりignoreされる。
- original PLY: `results/colmap/main-front/sparse-v1/sparse/{0,1,2}/sparse.ply`
- global PLY: `results/colmap/main-front/global-v1/global-sparse.ply`
