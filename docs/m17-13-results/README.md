# M17-13 Render-vs-photo comparison cycle — full variant results (Issue #239)

## What was run

The render-vs-photo comparison cycle (`scripts/m17_compare/run_cycle.sh`,
`full` variant, i.e. the base parts plus the plate-top equipment of
`scripts/m17_model/build_robot_top.py`) was re-run on DGX on 2026-12-21
against the current maintained model. The repository state used for the
run was commit `34cb415`; the comparison scripts and model scripts are
unchanged on `main` since that commit.

This is the first cycle record for the `full` variant that includes the
per-part render-only contribution fields (`render_only_px` and
`render_only_share`) added in Issue #230 and first recorded for the
`base` variant in M17-12 (`docs/m17-12-results/README.md`). No model,
script, alignment, or evaluation criterion was changed for this record.

## Method and selected views

The alignment (`docs/m16-01-results/result.json`), photo silhouette
method, and greedy farthest-azimuth view selection are unchanged from
M17-08 (`docs/m17-08-results/README.md`).

Selected frames (same selection as previous cycles):

| Frame | Sector |
| ---: | --- |
| 120 | front-right |
| 65 | rear-left |
| 93 | rear-right |

Per-part metrics are computed from the visible-part ID pass, with the
same definitions as M17-12: `visible_render_px`, `coverage` (fraction
of `visible_render_px` overlapping the photo mask; a silhouette-overlap
measure only), `render_only_px` (`visible_render_px` minus
photo-overlap pixels), and `render_only_share` (`render_only_px`
divided by the frame's total render-only pixels across all parts).

## Results (maintained model, full variant)

Overall results per frame:

| Frame | IoU | IoU (judged only) | Photo px | Render px | Render px with no valid depth |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 120 | 0.6793 | 0.7919 | 4894 | 4972 | 835 |
| 65 | 0.7154 | 0.9239 | 4021 | 5290 | 1225 |
| 93 | 0.6551 | 0.9084 | 4281 | 5742 | 1689 |

Per-part breakdown (`visible_render_px` / `coverage` / `render_only_px`
/ `render_only_share`):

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

## Consistency with previous full-variant records

The previous full-variant records are M17-09 cycle 2
(`docs/m17-09-results/README.md`, overall IoU `0.6756` / `0.7165` /
`0.6539`) and its Issue #210 placement correction recorded in M17-11
(frame 120 IoU `0.6758`; frames 65 / 93 unchanged at `0.7165` /
`0.6539`).

This re-run does **not** reproduce those overall IoU values exactly:

| Frame | M17-09/M17-11 record | This re-run | Difference |
| ---: | ---: | ---: | ---: |
| 120 | 0.6758 | 0.6793 | +0.0035 |
| 65 | 0.7165 | 0.7154 | -0.0011 |
| 93 | 0.6539 | 0.6551 | +0.0012 |

Judged-only IoU for frame 120 matches the M17-09 record exactly
(`0.7919`); frames 65 / 93 read `0.9239` / `0.9084` against the
M17-11-corrected `0.9300` / `0.9157`.

The corrected equipment placement of M17-11 **is** reproduced: the
`ControlBoard` visible pixel counts are `247` / `190` / `183` for
frames 120 / 65 / 93, matching the corrected record (`247` in frame
120; `190` / `183` in the rear views), and `ConnectorBlock` reads
`62` visible px in frame 120 as in the correction.

The remaining overall-IoU differences are consistent with the base
model having changed since the M17-09/M17-11 runs: the maintained
base model now includes the crescent rear edge adopted in M17-11,
which is also why the M17-12 base-variant re-run recorded different
overall IoU (`0.6910` / `0.7242` / `0.6606`) from the earlier base
records. No criterion or threshold is changed by this observation;
it is recorded as-is.

## Recorded observations (no new judgements or criteria)

1. **BasePlate remains the largest render-only contributor in every
   frame** (`0.5484` / `0.4122` / `0.3493` of each frame's total
   render-only pixels), as in the base variant (M17-12).
2. **BatteryBox is the second-largest contributor in every frame**
   (`0.3231` / `0.3120` / `0.2130`). Among the equipment parts it is
   the only one with a substantial render-only share; `ControlBoard`
   contributes at most `0.0348` (frame 65), and `ConnectorBlock`,
   `Motor_Left`, `Motor_Right`, and `Caster` contribute `0.0` or
   near-`0.0` in all frames.
3. **Far-side tire observability limit in rear views, as in M17-12:**
   the far-side tire has coverage `0.0000` in the rear views
   (`Tire_Right` in frame 65, `Tire_Left` in frame 93) and
   contributes its entire visible area to render-only (`162` px /
   `0.1151` in frame 65; `315` px / `0.1775` in frame 93). These
   areas are dominated by pixels with no valid depth, so this is
   primarily an observability limit, not an established geometry
   error.
4. **Axle is not visible in any selected view**, as in previous
   cycles.

## Re-running the cycle and tests

```bash
bash scripts/m17_compare/run_cycle.sh <Capture A .rrcapture package> <repo-root> <out-dir> full
```

Tests: `tests/test_m17_compare.py` — 29 tests, OK (`unittest`, DGX
venv), run against the same repository state as the cycle.

## Artefacts

Artefacts (renders, masks, overlays, `comparison.json`) are kept on
the DGX host outside the repository (no binaries in Git), in
`~/m17compare/cycle-full-r12/`.

- `comparison.json` SHA-256: `b84c75a71cc588e3d659fc46c59e028caf538ce9f3f6644bec367186b416c0c1`
