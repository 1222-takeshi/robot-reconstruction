# main-front COLMAP sparse モデル統合診断（M3-02D）

M3-02 の `results/colmap/main-front/sparse-v1/` は変更しない。診断出力、model text export、
model merger の中間出力とログはすべて ignore 対象の
`results/colmap/main-front/sparse-v1-consolidation/` に置いた。

実行環境は COLMAP 4.0.1（commit `17cb850`、CUDA build）である。実CLIの `mapper -h` は
`Mapper.max_model_overlap arg (=20)` を示した。model 1–2 の実測 overlap がちょうど20 images
であることはこの既定値と一致するが、これだけを断片化原因とは結論づけない。

## 原ベースライン

| model | registered images | points | observations | mean track length | mean reprojection error |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0 | 29 | 4,767 | 17,370 | 3.643801 | 1.070946 px |
| 1 | 56 | 4,490 | 14,529 | 3.235857 | 1.090851 px |
| 2 | 31 | 6,044 | 21,984 | 3.637326 | 1.122347 px |

## Pairwise overlap

COLMAP `model_converter --output_type TXT` で各 `images.txt` を読み、basename で選択manifestと
照合した。集計値からの推測ではない。

| pair | common images | unique in first | unique in second |
| --- | ---: | ---: | ---: |
| 0 vs 1 | 0 | 29 | 56 |
| 0 vs 2 | 0 | 29 | 31 |
| 1 vs 2 | 20 | 36 | 11 |

model 0–1 と model 0–2 の common image names はいずれもなし。

model 1–2 の共通 images:

`frame_000072_t000037_500000.jpg`, `frame_000073_t000038_000000.jpg`,
`frame_000074_t000038_500000.jpg`, `frame_000075_t000039_000000.jpg`,
`frame_000076_t000039_500000.jpg`, `frame_000077_t000040_000000.jpg`,
`frame_000078_t000040_500000.jpg`, `frame_000079_t000041_000000.jpg`,
`frame_000080_t000041_500000.jpg`, `frame_000081_t000042_000000.jpg`,
`frame_000082_t000042_500000.jpg`, `frame_000083_t000043_000000.jpg`,
`frame_000084_t000043_500000.jpg`, `frame_000085_t000044_000000.jpg`,
`frame_000086_t000044_500000.jpg`, `frame_000087_t000045_000000.jpg`,
`frame_000093_t000048_000000.jpg`, `frame_000094_t000048_500000.jpg`,
`frame_000095_t000049_000000.jpg`, `frame_000109_t000056_000000.jpg`.

モデル横断のユニーク登録画像は 96/120。未登録の24 images（timestamp seconds）は次のとおり。

| interval | unregistered frames |
| --- | --- |
| 17.0–18.5 | 31, 32, 33, 34 |
| 19.0–23.5 | 35, 37, 38, 39, 40, 41, 42, 43, 44 |
| 36.5 | 70 |
| 55.0 | 107 |
| 58.0–62.5 | 113, 114, 116, 117, 118, 119, 120, 121, 122 |

各番号は `frame_<6桁>_t<timestamp>.jpg` を表す。選択 manifest の reject（28、30）は含めない。

## Camera parameters

すべて `SIMPLE_RADIAL`、image size 2160×3840、principal point `(1080, 1920)` だった。

| model | focal length px | radial distortion |
| --- | ---: | ---: |
| 0 | 3343.9941823021354 | 0.059741135266531777 |
| 1 | 4880.2681888123925 | -0.043811696098673865 |
| 2 | 3270.3451904705603 | 0.054631014585867249 |

model 0 と2は近い一方、model 1は focal が約46–49%大きく、歪みの符号も逆である。単一動画由来の
共有 camera としては、3つの独立最適化解は broadly consistent ではないという観測結果である。
camera model や校正値の変更はしていない。

## Official model merger attempt

実CLI `model_merger -h` で確認した既定 `max_reproj_error=64` のまま、最強の overlap を持つ
model 1–2 を一度だけ試行した。

```bash
COLMAP="$HOME/.local/opt/colmap-4.0.1/install/bin/colmap"
"$COLMAP" model_merger \
  --input_path1 results/colmap/main-front/sparse-v1/sparse/1 \
  --input_path2 results/colmap/main-front/sparse-v1/sparse/2 \
  --output_path results/colmap/main-front/sparse-v1-consolidation/merge-1-2
```

コマンド終了コードは0だったが、`model-merger-1-2.log` は `=> Merge failed` と明記した。出力は
model 2 相当（31 images、6,044 points）であり、統合モデルではない。終了コードのみでは成否を
判定できないことを確認した。後続の global bundle adjustment はこの新規・非統合出力だけに実行され、
baseline は変更していない。この出力を有効な統合結果として使用しない。

model 0 は他モデルとの共通登録画像が0なので、公式 merger の根拠を満たさない。したがってここで停止する。

## 再現コマンド

以下は baseline を読むだけで、診断用 output を新規パスに作る。最初に実行した場合は `mkdir` の
出力先を空にする。`model_merger` のログに `=> Merge failed` があれば、BA・PLY・continuation に
進めない。

```bash
set -euo pipefail
base=results/colmap/main-front/sparse-v1
out=results/colmap/main-front/sparse-v1-consolidation
COLMAP="$HOME/.local/opt/colmap-4.0.1/install/bin/colmap"

test ! -e "$out" || { echo "refusing to overwrite $out" >&2; exit 1; }
mkdir -p "$out/original-models"
find "$base" -type f -print0 | sort -z | xargs -0 sha256sum > "$out/original-baseline.sha256"
.venv-m3-02/bin/python - <<'PY'
import json
from pathlib import Path
from scripts.run_colmap_sparse import verify_staged_frames
base = Path("results/colmap/main-front/sparse-v1")
summary = json.loads((base / "run-summary.json").read_text())
verify_staged_frames(
    Path("datasets/prepared/main-front/photogrammetry-v1"),
    Path("configs/selections/main-front-v1.json"),
    base / "selected-images",
    summary["staged_sha256"],
)
print("keep-only selected-images and prepared source hashes verified")
PY
for i in 0 1 2; do
  mkdir "$out/original-models/$i"
  "$COLMAP" model_converter --input_path "$base/sparse/$i" \
    --output_path "$out/original-models/$i" --output_type TXT
done

.venv-m3-02/bin/python - <<'PY'
import json
from itertools import combinations
from pathlib import Path
root = Path("results/colmap/main-front/sparse-v1-consolidation/original-models")
def names(index):
    return {Path(line.split()[-1]).name for line in (root / str(index) / "images.txt").read_text().splitlines()
            if line and not line.startswith("#") and len(line.split()) == 10}
models = {index: names(index) for index in range(3)}
for left, right in combinations(range(3), 2):
    print(left, right, sorted(models[left] & models[right]),
          len(models[left] - models[right]), len(models[right] - models[left]))
keep = {Path(item["frame"]).name: item["timestamp_seconds"]
        for item in json.loads(Path("configs/selections/main-front-v1.json").read_text())["frames"]
        if item["decision"] == "keep"}
print("union", sorted(set().union(*models.values())))
print("unregistered", [(name, keep[name]) for name in sorted(set(keep) - set().union(*models.values()))])
PY

mkdir "$out/merge-1-2"
"$COLMAP" model_merger --input_path1 "$base/sparse/1" --input_path2 "$base/sparse/2" \
  --output_path "$out/merge-1-2" > "$out/model-merger-1-2.log" 2>&1
rg '=> Merge (succeeded|failed)' "$out/model-merger-1-2.log"
sha256sum -c "$out/original-baseline.sha256"
```

実験時には `model_merger` の終了コード0を成功と誤認して、次の BA と PLY export も新規診断出力へ
実行した。ログの `=> Merge failed` を確認した時点でその出力を破棄せず保持し、有効な統合結果としては
扱わなかった。以後の実行では上記のログ判定を停止条件にする。

## Result

- Success level: **D** — モデルを信頼して統合できなかった。
- 合体されたモデルはない。registered images / percentage、points、observations、track length、
  reprojection error に新しい統合結果はない。
- 残存画像登録: **未試行**。coherent merged model がないため、既存 database をコピーした mapper
  continuation の前提を満たさない。
- feature extraction、matching、SIFT設定、camera model、reject frame、dense reconstruction は未変更／未実行。

## Validation

診断開始時に database、3つの sparse model、PLY、既存分析ファイルを含む通常ファイル41件の
SHA-256 manifest を `original-baseline.sha256` に記録し、終了時に `sha256sum -c` で全件一致を
確認した。`selected-images/` の120 symlink はバイト列を持たないため、M3-02 と同じ
`configs/selections/main-front-v1.json`（120 keep、2 reject）に対して、名前集合、symlink target、
prepared source SHA-256 を `verify_staged_frames()` で再検証した。診断のどのコマンドも
`sparse-v1` またはその staging/database を出力先にしていない。

## Visual artifacts

- original PLY: `results/colmap/main-front/sparse-v1/sparse/0/sparse.ply`
- original PLY: `results/colmap/main-front/sparse-v1/sparse/1/sparse.ply`
- original PLY: `results/colmap/main-front/sparse-v1/sparse/2/sparse.ply`
- consolidated PLY: なし（model merger failure）

`results/colmap/main-front/sparse-v1-consolidation/merge-1-2-ba.ply` は merger failure 後の
model 2 相当の診断出力であり、consolidated artifact ではない。
