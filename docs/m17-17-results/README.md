# M17-17 report_tables.py end-to-end generation and reconciliation — full variant (Issue #258)

## What was run

The table generator added in R20 (`scripts/m17_compare/report_tables.py`,
Issue #252, PR #253) was run end-to-end on a Mac on 2026-12-21, against
repository state `5010ae3` (current `main` at the time of the run). The
generated tables — the draft of a result-record README's table set — were
reconciled line by line against the existing full-variant record in
`docs/m17-13-results/README.md`.

No model, script, alignment, or evaluation criterion was changed for
this record, no new value or judgement is added, and the existing
M17-13 record is unchanged.

## Input: the actual full comparison.json was not available on the Mac

The M17-13 record lists the artefacts of the full-variant cycle,
including `comparison.json` (SHA-256
`b84c75a71cc588e3d659fc46c59e028caf538ce9f3f6644bec367186b416c0c1`),
as kept outside the repository (see the Artefacts section of
`docs/m17-13-results/README.md`).

For this run, the Mac used for the work was searched for that file
(the repository clone and its worktrees under the workspace,
Downloads, Documents, and the home directory to depth 5). The only
`comparison.json` files found were the copies of
`docs/m17-repro-222-results/comparison.json` (SHA-256
`a7811112b64e48f9e89c700ff59836aa308217a622e13bcea33c0277f6d3a3d9`),
which are a different artefact and not the full-variant cycle output.
The actual full `comparison.json` was therefore not available to this
Mac-only run, and no other host was used to retrieve it.

## Fallback input: fixture built from the recorded values

Following the method R20 used for the `base` variant in PR #253, the
end-to-end run was instead performed with a fixture built from the
recorded values: the `FULL` fixture in
`tests/test_m17_report_tables.py`, whose values are the M17-13 recorded
numbers, serialised as a `comparison.json`, together with a
`selection.json` holding the same test module's `SELECTION`
(frames 120 / 65 / 93 with sectors front-right / rear-left /
rear-right).

- Fixture `comparison.json` SHA-256 (as serialised for this run):
  `421524e05c43ca26ed7a2652454a641acf43e60ac0b00d4a3150a0830129af85`
- Model variant: `full`, views: 3

This scope must be read as-is: **this run is not a verification of the
actual full `comparison.json` file.** Its bytes and SHA-256 were not
checked here. The verification against the actual file was recorded
separately in PR #253. What this run verifies is that, on the Mac,
the generator CLI takes a `comparison.json`-shaped input plus a
selection and produces the full table set, and that the produced
tables reconcile with the M17-13 record.

## Generated draft tables

Output of:

```bash
python3 scripts/m17_compare/report_tables.py <comparison.json> \
    --selection <selection.json> --out <generated.md>
```

## Comparison tables (generated)

- Model variant: full
- Source: comparison.json
- SHA-256: 421524e05c43ca26ed7a2652454a641acf43e60ac0b00d4a3150a0830129af85
- Views: 3

| Frame | Sector |
| ---: | --- |
| 120 | front-right |
| 65 | rear-left |
| 93 | rear-right |

| Frame | IoU | IoU (judged only) | Photo px | Render px | Render px with no valid depth |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 120 | 0.6793 | 0.7919 | 4894 | 4972 | 835 |
| 65 | 0.7154 | 0.9239 | 4021 | 5290 | 1225 |
| 93 | 0.6551 | 0.9084 | 4281 | 5742 | 1689 |

| Frame | Part | `visible_render_px` | `coverage` | `render_only_px` | `render_only_share` |
| ---: | --- | ---: | ---: | ---: | ---: |
| 120 | BasePlate | 2068 | 0.7398 | 538 | 0.5484 |
| 120 | Tire_Left | 85 | 0.6706 | 28 | 0.0285 |
| 120 | Tire_Right | 1240 | 0.9250 | 93 | 0.0948 |
| 120 | Axle | 0 | - | 0 | 0.0 |
| 120 | BatteryBox | 1264 | 0.7492 | 317 | 0.3231 |
| 120 | ControlBoard | 247 | 1.0000 | 0 | 0.0 |
| 120 | ConnectorBlock | 62 | 1.0000 | 0 | 0.0 |
| 120 | Motor_Left | 0 | - | 0 | 0.0 |
| 120 | Motor_Right | 1 | 1.0000 | 0 | 0.0 |
| 120 | Caster | 5 | 0.0000 | 5 | 0.0051 |
| 65 | BasePlate | 2343 | 0.7525 | 580 | 0.4122 |
| 65 | Tire_Left | 1013 | 0.8253 | 177 | 0.1258 |
| 65 | Tire_Right | 162 | 0.0000 | 162 | 0.1151 |
| 65 | Axle | 0 | - | 0 | 0.0 |
| 65 | BatteryBox | 1521 | 0.7114 | 439 | 0.3120 |
| 65 | ControlBoard | 190 | 0.7421 | 49 | 0.0348 |
| 65 | ConnectorBlock | 61 | 1.0000 | 0 | 0.0 |
| 65 | Motor_Left | 0 | - | 0 | 0.0 |
| 65 | Motor_Right | 0 | - | 0 | 0.0 |
| 65 | Caster | 0 | - | 0 | 0.0 |
| 93 | BasePlate | 2470 | 0.7490 | 620 | 0.3493 |
| 93 | Tire_Left | 315 | 0.0000 | 315 | 0.1775 |
| 93 | Tire_Right | 805 | 0.5019 | 401 | 0.2259 |
| 93 | Axle | 0 | - | 0 | 0.0 |
| 93 | BatteryBox | 1957 | 0.8068 | 378 | 0.2130 |
| 93 | ControlBoard | 183 | 0.6667 | 61 | 0.0344 |
| 93 | ConnectorBlock | 6 | 1.0000 | 0 | 0.0 |
| 93 | Motor_Left | 0 | - | 0 | 0.0 |
| 93 | Motor_Right | 6 | 1.0000 | 0 | 0.0 |
| 93 | Caster | 0 | - | 0 | 0.0 |

## Reconciliation against the M17-13 record

Each generated data row was compared verbatim against the tables in
`docs/m17-13-results/README.md`:

| Table | Matching rows | Generated rows |
| --- | ---: | ---: |
| Selected frames (Frame / Sector) | 3 | 3 |
| Overall results | 3 | 3 |
| Per-part breakdown | 30 | 30 |
| Total | 36 | 36 |

All 36 generated data rows match the M17-13 record verbatim, and the
three table headers also match. There were no differing rows in the
generated table set.

## Explicitly out of generation scope

The M17-13 record also contains a hand-written contrast table
(previous M17-09/M17-11 record, this re-run, difference — 3 data
rows). That table compares two different cycles and cannot be
generated from a single `comparison.json`, so it is **not** a
generation target of `report_tables.py` and is excluded from the
36-row reconciliation above, as already noted in PR #253.

## Tests

Run on the Mac against the same repository state (`5010ae3`):

- `tests/test_m17_report_tables.py`, `tests/test_m17_compare.py`,
  `tests/test_m17_index.py`: 56 tests, OK (3 skipped).
