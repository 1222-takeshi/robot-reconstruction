# Measurement checklist generator

Extracts top-level numeric parameter assignments tagged `[provisional]` or
`[estimated]` from the M17 model scripts and prints a checklist. The scripts
are parsed with `ast` and `tokenize`; they are never imported or executed, and
no `bpy` dependency is needed. Standard library only (Python 3.9+).

```bash
# Default: the three maintained model scripts
python3 scripts/m17_checklist/generate_checklist.py

# Explicit scripts (repeatable), JSON output, write to a file
python3 scripts/m17_checklist/generate_checklist.py \
    --model-script scripts/m17_model/build_robot_base.py \
    --format json --out checklist.json
```

Options:

- `--model-script PATH` (repeatable) — scan only the given scripts instead of
  `build_robot_base.py`, `build_robot_top.py`, and `build_mount_example.py`.
- `--format {markdown,json}` — output format (default: `markdown`).
- `--out PATH` — write to a file instead of stdout.

Each entry contains the parameter name, current numeric value, provenance
(`provisional` or `estimated`), source file, and note text from the trailing
comment (including continuation comment lines) or a contiguous comment block
directly above the assignment. Ordering is deterministic: source file, then
parameter name. `[measured]`, `[derived]`, and untagged assignments are
excluded.

Limitations: only numeric literal assignments (`NAME = number`, including a
leading sign) are considered; computed expressions such as
`PLATE_BOTTOM_MM = PLATE_TOP_MM - ...` are not evaluated or listed.
