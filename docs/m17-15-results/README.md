# M17-15 Render-vs-photo comparison — cross-variant results (Issue #244)

## Scope and sources

This document integrates the per-part render-only contribution records
of M17-12 (`base` variant, `docs/m17-12-results/README.md`, Issue #233)
and M17-13 (`full` variant, `docs/m17-13-results/README.md`, Issue #239)
into one cross-variant comparison.

No new cycle was run, and no model, script, alignment, or evaluation
criterion was changed. The sources for this document are exclusively
the two records listed above.

## Method, selected views, and metric definitions

Both source records use the same alignment
(`docs/m16-01-results/result.json`), photo silhouette method, greedy
farthest-azimuth view selection (unchanged from M17-08,
`docs/m17-08-results/README.md`), and maintained base model (which
includes the crescent rear edge adopted in M17-11). The `full` variant
adds the plate-top equipment of `scripts/m17_model/build_robot_top.py`
to the `base` variant (`scripts/m17_model/build_robot_base.py`).

Selected frames (same in both records):

| Frame | Sector |
| ---: | --- |
| 120 | front-right |
| 65 | rear-left |
| 93 | rear-right |

Per-part metrics are computed from the visible-part ID pass, with the
same definitions as in M17-12 and M17-13:

- `visible_render_px`: visible rendered pixels decoded for the part.
- `coverage`: fraction of `visible_render_px` overlapping the photo
  mask (a silhouette-overlap measure only; it does not establish part
  identity in the photo).
- `render_only_px`: `visible_render_px` minus photo-overlap pixels for
  that part.
- `render_only_share`: `render_only_px` divided by the frame's total
  render-only pixels across all parts (`0.0` when the frame total is 0).

## Overall comparison (base vs full)

| Frame | Variant | IoU | IoU (judged only) | Photo px | Render px | Render px with no valid depth |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 120 | base | 0.6910 | 0.8008 | 4894 | 4848 | 790 |
| 120 | full | 0.6793 | 0.7919 | 4894 | 4972 | 835 |
| 65 | base | 0.7242 | 0.9327 | 4021 | 5224 | 1199 |
| 65 | full | 0.7154 | 0.9239 | 4021 | 5290 | 1225 |
| 93 | base | 0.6606 | 0.9070 | 4281 | 5676 | 1629 |
| 93 | full | 0.6551 | 0.9084 | 4281 | 5742 | 1689 |

## Per-part comparison (base vs full)

Parts present only in the `full` variant (`BatteryBox`, `ControlBoard`,
`ConnectorBlock`, `Motor_Left`, `Motor_Right`, `Caster`) are marked `-`
in all `base` columns.

| Frame | Part | base `visible_render_px` | base `coverage` | base `render_only_px` | base `render_only_share` | full `visible_render_px` | full `coverage` | full `render_only_px` | full `render_only_share` |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 120 | BasePlate | 3285 | 0.7933 | 679 | 0.7832 | 2068 | 0.7398 | 538 | 0.5484 |
| 120 | Tire_Left | 323 | 0.7059 | 95 | 0.1096 | 85 | 0.6706 | 28 | 0.0285 |
| 120 | Tire_Right | 1240 | 0.9250 | 93 | 0.1073 | 1240 | 0.9250 | 93 | 0.0948 |
| 120 | Axle | 0 | - | 0 | 0.0 | 0 | - | 0 | 0.0 |
| 120 | BatteryBox | - | - | - | - | 1264 | 0.7492 | 317 | 0.3231 |
| 120 | ControlBoard | - | - | - | - | 247 | 1.0000 | 0 | 0.0 |
| 120 | ConnectorBlock | - | - | - | - | 62 | 1.0000 | 0 | 0.0 |
| 120 | Motor_Left | - | - | - | - | 0 | - | 0 | 0.0 |
| 120 | Motor_Right | - | - | - | - | 1 | 1.0000 | 0 | 0.0 |
| 120 | Caster | - | - | - | - | 5 | 0.0000 | 5 | 0.0051 |
| 65 | BasePlate | 3825 | 0.7966 | 778 | 0.5802 | 2343 | 0.7525 | 580 | 0.4122 |
| 65 | Tire_Left | 1013 | 0.8253 | 177 | 0.1320 | 1013 | 0.8253 | 177 | 0.1258 |
| 65 | Tire_Right | 386 | 0.0000 | 386 | 0.2878 | 162 | 0.0000 | 162 | 0.1151 |
| 65 | Axle | 0 | - | 0 | 0.0 | 0 | - | 0 | 0.0 |
| 65 | BatteryBox | - | - | - | - | 1521 | 0.7114 | 439 | 0.3120 |
| 65 | ControlBoard | - | - | - | - | 190 | 0.7421 | 49 | 0.0348 |
| 65 | ConnectorBlock | - | - | - | - | 61 | 1.0000 | 0 | 0.0 |
| 65 | Motor_Left | - | - | - | - | 0 | - | 0 | 0.0 |
| 65 | Motor_Right | - | - | - | - | 0 | - | 0 | 0.0 |
| 65 | Caster | - | - | - | - | 0 | - | 0 | 0.0 |
| 93 | BasePlate | 4407 | 0.8071 | 850 | 0.4956 | 2470 | 0.7490 | 620 | 0.3493 |
| 93 | Tire_Left | 464 | 0.0000 | 464 | 0.2706 | 315 | 0.0000 | 315 | 0.1775 |
| 93 | Tire_Right | 805 | 0.5019 | 401 | 0.2338 | 805 | 0.5019 | 401 | 0.2259 |
| 93 | Axle | 0 | - | 0 | 0.0 | 0 | - | 0 | 0.0 |
| 93 | BatteryBox | - | - | - | - | 1957 | 0.8068 | 378 | 0.2130 |
| 93 | ControlBoard | - | - | - | - | 183 | 0.6667 | 61 | 0.0344 |
| 93 | ConnectorBlock | - | - | - | - | 6 | 1.0000 | 0 | 0.0 |
| 93 | Motor_Left | - | - | - | - | 0 | - | 0 | 0.0 |
| 93 | Motor_Right | - | - | - | - | 6 | 1.0000 | 0 | 0.0 |
| 93 | Caster | - | - | - | - | 0 | - | 0 | 0.0 |

## Recorded changes (no new judgements or criteria)

1. **BasePlate remains the largest render-only contributor in every
   frame in both variants:** `BasePlate` `render_only_share` is
   `0.7832` (`base`) vs `0.5484` (`full`) in frame 120, `0.5802`
   (`base`) vs `0.4122` (`full`) in frame 65, and `0.4956` (`base`) vs
   `0.3493` (`full`) in frame 93. Its `render_only_px` is `679` / `778`
   / `850` in `base` vs `538` / `580` / `620` in `full`, as recorded in
   M17-12 and M17-13.
2. **BatteryBox is the second-largest render-only contributor in every
   full-variant frame:** as recorded in M17-13, `BatteryBox` accounts
   for `0.3231` (`317` px) in frame 120, `0.3120` (`439` px) in frame
   65, and `0.2130` (`378` px) in frame 93. Among the equipment parts,
   it is the only one with a substantial render-only share;
   `ControlBoard` contributes at most `0.0348` (frame 65; `0.0` in
   frame 120, `0.0344` in frame 93), and `ConnectorBlock`,
   `Motor_Left`, `Motor_Right`, and `Caster` contribute `0.0` or
   near-`0.0` (`0.0051` for `Caster` in frame 120) in all frames.
3. **Overall IoU in full vs base:** overall IoU is `0.6793` (`full`) vs
   `0.6910` (`base`) in frame 120, `0.7154` (`full`) vs `0.7242`
   (`base`) in frame 65, and `0.6551` (`full`) vs `0.6606` (`base`) in
   frame 93. Judged-only IoU is `0.7919` (`full`) vs `0.8008` (`base`)
   in frame 120, `0.9239` (`full`) vs `0.9327` (`base`) in frame 65,
   and `0.9084` (`full`) vs `0.9070` (`base`) in frame 93.
4. **Far-side tire observability limit in rear views in both
   variants:** the far-side tire has coverage `0.0000` in both variants
   in the rear views and contributes its entire visible area to
   render-only: `Tire_Right` in frame 65 (`386` px / `0.2878` share in
   `base`; `162` px / `0.1151` share in `full`) and `Tire_Left` in
   frame 93 (`464` px / `0.2706` share in `base`; `315` px / `0.1775`
   share in `full`). As recorded in M17-08, M17-12, and M17-13, these
   areas are dominated by pixels with no valid depth, so this is
   primarily an observability limit, not an established geometry error.
5. **Axle is not visible in any selected view in either variant:**
   `Axle` has `0` visible rendered pixels in frames 120, 65, and 93 in
   both `base` and `full`.

## Note on full-variant overall IoU vs previous records

As recorded in M17-13, the previous full-variant records are M17-09
cycle 2 (`docs/m17-09-results/README.md`, overall IoU `0.6756` /
`0.7165` / `0.6539`) and its Issue #210 placement correction recorded
in M17-11 (frame 120 IoU `0.6758`; frames 65 / 93 unchanged at `0.7165`
/ `0.6539`). The M17-13 re-run did **not** reproduce those overall IoU
values exactly:

| Frame | M17-09/M17-11 record | M17-13 re-run | Difference |
| ---: | ---: | ---: | ---: |
| 120 | 0.6758 | 0.6793 | +0.0035 |
| 65 | 0.7165 | 0.7154 | -0.0011 |
| 93 | 0.6539 | 0.6551 | +0.0012 |

Judged-only IoU for frame 120 matches the M17-09 record (`0.7919`)
exactly; frames 65 / 93 read `0.9239` / `0.9084` against the
M17-11-corrected `0.9300` / `0.9157`.

The corrected equipment placement of M17-11 **is** reproduced:
`ControlBoard` reads `247` / `190` / `183` visible px in frames 120 /
65 / 93, and `ConnectorBlock` reads `62` visible px in frame 120.

As recorded in M17-13, the remaining overall-IoU differences are
consistent with the base model having changed since the M17-09/M17-11
runs (the maintained base model includes the crescent rear edge adopted
in M17-11, which is also why the M17-12 base-variant re-run recorded
overall IoU `0.6910` / `0.7242` / `0.6606`, matching the M17-11
adoption record in `docs/m17-10-results/README.md` at 4 decimal
places). No criterion or threshold is changed by this observation; it
is recorded as-is.

## Sources and record status

- `docs/m17-12-results/README.md` — M17-12 `base` variant results
  (Issue #233; `comparison.json` SHA-256:
  `cb3d84ba5a0257b94a063b69586e9bc0562bc98afc5a876f558c392865816114`).
- `docs/m17-13-results/README.md` — M17-13 `full` variant results
  (Issue #239; `comparison.json` SHA-256:
  `b84c75a71cc588e3d659fc46c59e028caf538ce9f3f6644bec367186b416c0c1`).

This document is a records integration only; no new cycle was run and
no model, script, alignment, or evaluation criterion was changed.
