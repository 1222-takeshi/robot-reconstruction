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
