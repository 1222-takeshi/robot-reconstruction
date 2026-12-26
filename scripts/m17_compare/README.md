# M17 comparison tools

Tools for the render-vs-photo comparison cycle of the M17 model
(`run_cycle.sh`, `run_all_variants.sh`) and for turning a finished
cycle's `comparison.json` into the result-record tables
(`report_tables.py`).

## Generating the record tables: `report_tables.py`

`report_tables.py` reads one cycle's `comparison.json` and generates
the table set used in the result records (for example
`docs/m17-12-results/` and `docs/m17-13-results/`):

- a selected-frames table (frame / sector), when selection data is
  available,
- the overall results table (IoU, judged-only IoU, pixel counts),
- the per-part breakdown table (`visible_render_px`, `coverage`,
  `render_only_px`, `render_only_share`).

The generated header records the model variant, the source file name,
its SHA-256, and the view count. The generator adds no judgement text;
the record's prose is written separately. Tables that compare two
different cycles (such as the hand-written contrast table in
`docs/m17-13-results/`) are not generated from a single
`comparison.json` and are out of scope.

### Usage

```bash
python3 scripts/m17_compare/report_tables.py <comparison.json>
python3 scripts/m17_compare/report_tables.py <comparison.json> \
    --selection <selection.json> --out <generated.md>
```

- `comparison` (positional): the cycle's `comparison.json`.
- `--selection`: a `selection.json` as written by the cycle (its
  `selected` list). When omitted, the `selected` field embedded in
  `comparison.json` is used if present; otherwise no selected-frames
  table is generated.
- `--out`: write the Markdown to this file instead of stdout. The
  output file must not be the same file as an input; the tool refuses
  to overwrite its inputs.

### Regenerating the tables from the recorded-values fixture

The end-to-end run recorded in `docs/m17-17-results/` used a fixture
built from the recorded values (the actual full-variant
`comparison.json` is kept outside the repository). To reproduce that
run, serialise the `FULL` and `SELECTION` fixtures from
`tests/test_m17_report_tables.py` and feed them to the CLI:

```bash
python3 - <<'EOF'
import importlib.util, json
spec = importlib.util.spec_from_file_location(
    "fixtures", "tests/test_m17_report_tables.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
json.dump(mod.FULL, open("/tmp/comparison.json", "w"))
json.dump({"selected": mod.SELECTION}, open("/tmp/selection.json", "w"))
EOF
python3 scripts/m17_compare/report_tables.py /tmp/comparison.json \
    --selection /tmp/selection.json --out /tmp/generated.md
```

The generated tables reconcile with the M17-13 record: 36 of 36 data
rows (3 selected frames, 3 overall, 30 per-part), as recorded in
`docs/m17-17-results/README.md`. The same check against the test
fixtures runs in the test suite:

```bash
python3 -m pytest tests/test_m17_report_tables.py -q
```

## Mounting an external candidate model

For the Claude 3D Builds comparison (Issue #728), a candidate model
is mounted into the same cycle instead of the maintained model. The
conversion is the one pre-registered in
`docs/m17-3dbuilds-01-preregistration/README.md` (section 2.2): unit
conversion and the axis convention only, never dimension-fitting
deformation. The full procedure and its proxy-input verification are
recorded in `docs/m17-309-results/README.md`.

The candidate arrives as one mesh file (STL or OBJ) per base part
(BasePlate, Tire_Left, Tire_Right, Axle). 3MF and STEP are not
supported. `candidate_import.py` reads
them with forward_axis="Y" / up_axis="Z" (the convention
`build_robot_base.py` writes its model.stl with) and bakes the unit
scale into the vertices (mm inputs are multiplied by 0.001):

```bash
BLENDER --background --python-exit-code 1 \
    --python scripts/m17_compare/render_candidate.py -- \
    --selection <selection.json> --out-dir <dir> --unit mm \
    --part BasePlate=<file.stl> --part Tire_Left=<file.stl> \
    --part Tire_Right=<file.stl> --part Axle=<file.stl>
BLENDER --background --python-exit-code 1 \
    --python scripts/m17_compare/extract_candidate.py -- \
    --unit mm --out <extracted.json> \
    --part BasePlate=<file.stl> --part Tire_Left=<file.stl> \
    --part Tire_Right=<file.stl> --part Axle=<file.stl>
```

`render_candidate.py` reuses render_views.py's scene, camera and
ID-colour pass and writes the usual cycle artefacts plus
candidate_log.json (source file names and SHA-256, missing parts, frame
check).
`extract_candidate.py` measures the 11 registered dimensions from the
imported geometry; the two hub items use the geometric definition in
the `candidate_geometry.py` docstring because mesh files carry no
material names.

`run_cycle.sh` は維持モデル用の従来経路。外部候補の比較前に
[事前登録第7節](../../docs/m17-3dbuilds-01-preregistration/README.md) の
base 記録値を再現できることを確認する。外部候補では、選択した全視点について
`photo_mask.py` を視点ごとに実行し、
`--reference-bbox scripts/m17_compare/reference_bbox.json` を指定する。
margin は既定の 20 mm とする。その後
`compare.py --model-variant base --require-reference-bbox` を個別に実行し、
全視点の stats とマスクを検査してから IoU を計算する。

候補自身の `bbox.json` は幾何の記録として保存し、写真マスクの生成には
使用しない。候補自身の bbox で切り出すと、写真マスクが候補ごとに変わり、
IoU を現行記録と同じ条件で比較できない。記録済みのレンダリングを使い、
bbox だけを変えた実測では、IoU が最大約 0.01 変動した。

Rules that apply before any value is used:

- **Part mapping.** Files are accepted only if they correspond to the
  four parts BasePlate, Tire_Left, Tire_Right and Axle, or to a single
  `Combined` mesh. Beyond matching names, do not assign extra parts to
  one of the four and do not join files. An output split any other way
  (hub disc in its own file, axle joined to the plate or a tire, and so
  on) is not accepted by this procedure; write
  「部品分割が手順の前提と異なる」 (the part split differs from what the
  procedure assumes) in the run record. Giving the same `--part` name
  twice is an error.
- **Missing parts.** Leave out the `--part` for a part the candidate
  does not have. It is not rendered, and every item that depends on it
  is null with the reason in `notes` (never 0.0).
- **Single merged mesh.** Pass it alone as `--part Combined=<file>`.
  Extraction reports all 11 items as null and makes no frame check.
  `render_candidate.py` rejects it, so no IoU is available. Do not
  split the mesh by hand.
- **Frame check.** The candidate must be authored in the robot frame:
  axle centre (without an Axle, the midpoint of the tires) within
  1.0 mm of the origin on each axis, `Tire_Left` at +Y, `Tire_Right` at
  -Y. No translation or rotation is applied. A failure stops the run;
  it is not a "not extractable" result. With a single tire and no
  Axle only that tire's side can be checked, and with neither there is
  no check.
  The check does not detect a front/back plus up/down flip (180 degrees
  about Y).
- **Hub values.** Compare the hub face planes reported in `notes` with
  the shape before using them; the limits of the definition are listed
  in the `candidate_geometry.py` docstring.
- **Unit check.** A largest overall extent under 10 mm or over 5000 mm
  stops the run, as `--unit` probably does not match the files.

The pure geometry is tested without Blender:

```bash
python3 -m pytest tests/test_m17_candidate.py -q
```

## Running the cycle on a Mac

`run_cycle.sh` takes both of its tool paths from environment
variables, so a Mac run is a matter of pointing them at the Mac
tools. This procedure is documented from the read-only surveys in
`docs/m17-18-results/`, `docs/m17-20-results/` and
`docs/m17-22-results/`; a full cycle has not been run on a Mac yet,
and the points marked unverified below are still open.

```bash
export M17COMPARE_PY=<python with numpy and Pillow>
export M17COMPARE_BLENDER=$HOME/Applications/Blender.app/Contents/MacOS/Blender
bash scripts/m17_compare/run_cycle.sh <package.rrcapture> <repo-root> [out-dir] [base|full]
```

- `M17COMPARE_PY` — the default (`~/m17compare/venv/bin/python`)
  does not exist on a Mac. The cycle's host-side steps need numpy
  and Pillow (`photo_mask.py`, `compare.py`); the Mac system
  python3 (3.9.6) has Pillow but not numpy, so a prepared
  environment is still required. Preparing one is an environment
  change and is out of scope here. The selection step
  (`list_frames.py`) is pure stdlib and needs neither package
  (see `docs/m17-22-results/`).
- `M17COMPARE_BLENDER` — the default (`~/rr185-run/run-blender.sh`)
  is the DGX user-space Blender 4.0.2 wrapper and does not exist on
  a Mac. Blender 4.2.9 LTS is installed at `~/Applications/Blender.app`
  and runs headless `bpy`; model generation on 4.2.9 is confirmed
  for the base script (`docs/m17-19-results/`) and for the
  equipment builders through the library path
  (`docs/m17-21-results/`). `render_views.py` itself has not been
  run on a Mac yet, so the substitution is unverified end to end.
- The maintained model scripts' `main()` still uses the pre-4.2 STL
  export operator, but that operator sits inside `main()` only and
  does not affect the cycle, which loads the scripts as libraries.
- `run_all_variants.sh` can be used the same way (it calls
  `run_cycle.sh`). Its surfaceless fallback is an EGL path and does
  not apply on macOS (Metal); its GPU check uses `nvidia-smi`,
  which is absent on a Mac, and only prints a warning there.
- Capture packages for the cycle input are on the Mac under the
  repository's `capture-data/` and in `~/Downloads/`
  (`docs/m17-18-results/`).

Remaining before a Mac cycle result can be compared with the
recorded DGX values: prepare the host Python environment above, run
one cycle, and reconcile the rendered output against the recorded
IoU values (the cross-version, cross-platform reproducibility point
in `docs/m17-20-results/`).
