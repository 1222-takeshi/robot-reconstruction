# Measurement checklist generator

Extracts top-level numeric parameter assignments tagged `[provisional]` or
`[estimated]` from the M17 model scripts and prints a checklist. The scripts
are parsed with `ast` and `tokenize`; they are never imported or executed, and
no `bpy` dependency is needed. Standard library only (Python 3.9+).

```bash
# Default: the four maintained model scripts
python3 scripts/m17_checklist/generate_checklist.py

# Explicit scripts (repeatable), JSON output, write to a file
python3 scripts/m17_checklist/generate_checklist.py \
    --model-script scripts/m17_model/build_robot_base.py \
    --format json --out checklist.json
```

Options:

- `--model-script PATH` (repeatable) — scan only the given scripts instead of
  `build_mount_example.py`, `build_robot_base.py`, `build_robot_base_v2.py`,
  and `build_robot_top.py`.
- `--format {markdown,json}` — output format (default: `markdown`).
- `--out PATH` — write to a file instead of stdout.

Each entry contains the parameter name, current numeric value, provenance
(`provisional` or `estimated`), source file, and note text from the trailing
comment (including indented continuation comment lines contiguous with the
assignment) or a contiguous comment block directly above the assignment.
Ordering is deterministic: source file, then parameter name. `[measured]`,
`[derived]`, and untagged assignments are excluded.

Limitations: only tagged assignments whose value is a plain numeric literal
(`NAME = number`, including a leading sign) are considered; tagged assignments
whose value is not a plain numeric literal — computed expressions such as
`PLATE_BOTTOM_MM = PLATE_TOP_MM - ...`, containers such as lists/tuples/dicts,
and other non-literal values — are skipped without evaluation.

## Linking the checklist to the fit-check session

Generate a JSON checklist, then see which entries a fit-check step records
(a step parameter matches an entry when its name, ignoring any trailing
`[...]` suffix such as `[front]`, equals the entry name):

```bash
python3 scripts/m17_checklist/generate_checklist.py --format json --out checklist.json
python3 scripts/m17_fitcheck/checklist_link.py checklist.json          # mapping + unlinked list
python3 scripts/m17_fitcheck/checklist_link.py checklist.json --steps  # plus a per-step summary
```

`checklist_link.py` exit codes: `0` every entry is linked, `1` at least one
entry is unlinked, `2` the checklist could not be read or is invalid
(wrong schema, missing `entries`, entry missing a required key, bad JSON).

The fit-check tool accepts the same file:

```bash
python3 scripts/m17_fitcheck/fitcheck.py --checklist checklist.json          # summary at session start
python3 scripts/m17_fitcheck/fitcheck.py --check --checklist checklist.json  # summary after the report
```

The summary is printed in a separate section. Unlinked checklist entries are
informational only: they are not counted as missing data, and the `--check`
exit code still depends only on missing fit-check data.
