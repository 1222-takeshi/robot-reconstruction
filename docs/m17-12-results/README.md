# M17-12 Render-vs-photo comparison cycle — results (Issue #233)

## What was run

The render-vs-photo comparison cycle (`scripts/m17_compare/run_cycle.sh`,
`base` variant) was re-run on DGX on 2026-12-21 against the current
maintained base model (`scripts/m17_model/build_robot_base.py`, which
includes the crescent rear edge adopted in M17-11).

This is the first cycle record that includes the per-part render-only
contribution fields (`render_only_px` and `render_only_share`) added in
Issue #230. No model, script, alignment, or evaluation criterion was
changed for this record.

## Method and selected views

The alignment (`docs/m16-01-results/result.json`), photo silhouette
method (confidence-filtered depth unprojection cropped to the model
bounding box dilated by 20 mm on the 256x192 depth grid), and greedy
farthest-azimuth view selection are unchanged from M17-08
(`docs/m17-08-results/README.md`).

Selected frames (same selection as previous cycles):

| Frame | Sector |
| ---: | --- |
| 120 | front-right |
| 65 | rear-left |
| 93 | rear-right |

Per-part metrics are computed from the visible-part ID pass:

- `visible_render_px`: visible rendered pixels decoded for the part.
- `coverage`: fraction of `visible_render_px` overlapping the photo
  mask (a silhouette-overlap measure only; it does not establish part
  identity in the photo).
- `render_only_px`: `visible_render_px` minus photo-overlap pixels for
  that part.
- `render_only_share`: `render_only_px` divided by the frame's total
  render-only pixels across all parts (`0.0` when the frame total is 0).

## Results (maintained base model)

Overall results per frame:

| Frame | IoU | IoU (judged only) | Photo px | Render px | Render px with no valid depth |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 120 | 0.6910 | 0.8008 | 4894 | 4848 | 790 |
| 65 | 0.7242 | 0.9327 | 4021 | 5224 | 1199 |
| 93 | 0.6606 | 0.9070 | 4281 | 5676 | 1629 |

**Consistency with M17-11:** these overall IoU (`0.6910` / `0.7242` /
`0.6606`) and judged-only IoU (`0.8008` / `0.9327` / `0.9070`) values
match the current maintained model's recorded values in
`docs/m17-10-results/README.md` (M17-11 adoption section) exactly at 4
decimal places.

Per-part breakdown (`visible_render_px` / `coverage` / `render_only_px`
/ `render_only_share`):

| Frame | Part | `visible_render_px` | `coverage` | `render_only_px` | `render_only_share` |
| ---: | --- | ---: | ---: | ---: | ---: |
| 120 | BasePlate | 3285 | 0.7933 | 679 | 0.7832 |
| 120 | Tire_Left | 323 | 0.7059 | 95 | 0.1096 |
| 120 | Tire_Right | 1240 | 0.9250 | 93 | 0.1073 |
| 120 | Axle | 0 | - | 0 | 0.0 |
| 65 | BasePlate | 3825 | 0.7966 | 778 | 0.5802 |
| 65 | Tire_Left | 1013 | 0.8253 | 177 | 0.1320 |
| 65 | Tire_Right | 386 | 0.0000 | 386 | 0.2878 |
| 65 | Axle | 0 | - | 0 | 0.0 |
| 93 | BasePlate | 4407 | 0.8071 | 850 | 0.4956 |
| 93 | Tire_Left | 464 | 0.0000 | 464 | 0.2706 |
| 93 | Tire_Right | 805 | 0.5019 | 401 | 0.2338 |
| 93 | Axle | 0 | - | 0 | 0.0 |

## Recorded observations (no new judgements or criteria)

1. **BasePlate is the largest render-only contributor in every frame:**
   `BasePlate` accounts for `0.78` / `0.58` / `0.50` of each frame's
   total render-only pixels (`0.7832` in frame 120, `0.5802` in frame
   65, `0.4956` in frame 93).
2. **Far-side tire observability limit in rear views:** the far-side
   tire has coverage `0.0` (`0.0000`) in the rear views (`Tire_Right` in
   frame 65 and `Tire_Left` in frame 93) and contributes its entire
   visible area to render-only (`386` px / `0.2878` share in frame 65;
   `464` px / `0.2706` share in frame 93). As recorded in M17-08, these
   areas are dominated by pixels with no valid depth, so this is
   primarily an observability limit, not an established geometry error.
3. **Axle is not visible in any selected view:** `Axle` has `0` visible
   rendered pixels in frames 120, 65, and 93, as in previous cycles.

## Re-running the cycle and tests

Reproduction (same as M17-08):

```bash
bash scripts/m17_compare/run_cycle.sh <Capture A .rrcapture package> <repo-root> <out-dir> base
```

Tests: `tests/test_m17_compare.py` — 29 tests, OK (`unittest`, DGX
venv).

## Artefacts

Artefacts (renders, masks, overlays, `comparison.json`) are kept on the
DGX host outside the repository (no binaries in Git).

- `comparison.json` SHA-256: `cb3d84ba5a0257b94a063b69586e9bc0562bc98afc5a876f558c392865816114`
