# M17-10 Refined rear plate outline, slots and holes — results (Issue #204)

## Purpose

Refine the one part of the maintained model
(`scripts/m17_model/build_robot_base.py`, v1) that its own results
document (M17-04) flags as a visual approximation: the plate's rear
end. The real rear section is a shallow crescent pierced by slots and
small holes; v1 models it as an arc-plus-rounded-corners outline with
no openings. The refinement is built as a separate variant script,
`scripts/m17_model/build_robot_base_v2.py`; v1 is not modified.
Measured dimensions are not changed anywhere; every added feature is
`[estimated]` from photographs.

## Photo evidence

Frozen Capture A full-resolution frames, inspected for this issue:

- Frame 65 (rear-left view): the close-up of one rear corner tab shows
  a rounded, continuously curved rear edge, ONE small round hole near
  the corner, and ONE elongated slot inboard of it whose long axis
  runs along the plate's long direction (X).
- Frame 93 (rear-right view): both rear corners show the same pattern
  (one slot + one small hole per corner), and the rear edge between
  them is a smooth convex curve, not a flat segment.
- Frame 120 (front-right view) and the M16-02 notes: the wider front
  and rear sections (about 110 mm) vs the measured narrow section are
  already in v1; the front end is out of scope here.

## Changes (v2 vs v1, plate only)

| Feature | Parameters (all `[estimated]`) | Source |
| --- | --- | --- |
| Crescent rear edge | corner-arc start points move 3.0 mm forward of the rear apex (`REAR_CRESCENT_DROP_MM`); the flat rear segment is replaced by a circular arc of radius 39.0 mm through those points and the apex (x_rear, 0), so the measured plate length and end gaps are unchanged | Capture A frames 65 / 93 |
| Rear slot, one per corner | stadium profile, centre (x_rear + 26.0, ±36.0), overall length 18.0 mm along X, width 4.5 mm, cut through | Capture A frames 65 / 93 |
| Rear hole, one per corner | diameter 3.5 mm, centre (x_rear + 13.0, ±42.0), cut through | Capture A frames 65 / 93 |

Implementation notes: the outline keeps v1's elliptical corner arcs
(radii 22 × 40 mm, centres shifted +3.0 mm in X in crescent mode) and
samples the crescent arc with the same arc helper. Slots and holes are
boolean EXACT differences applied to the plate prism; the script
checks the volume removed by each cutter against that cutter's
tessellated polygon area times the plate thickness (±10%), so a
single silently failed boolean cannot pass. The minimum wall between
a cut and the outline is 9.8 mm for the slots and 2.0 mm for the
holes (hole centre 3.7 mm from the outline; the hole sits near the
corner tip, as photographed). Two module-level switches
(`REAR_OUTLINE_MODE`, `REAR_FEATURES`) exist only for the ablation
runs below; the shipped defaults are the full v2. Positions are
relative to the rear apex, so the scorer's perturbation overrides keep
the features inside the outline (wall distances are unchanged under
both perturbations).

Extracted dimensions of v2 are identical to v1's (all 11 values,
including plate length 206.3 mm and the +0.25 mm end-gap closure
split).

## Verification — deterministic gate (repo scorer)

`scripts/m17_scorer/score_run.py` on the v2 script, DGX Blender 4.0.2
wrapper: **all 8 sub-checks pass** (rerun clean; perturbation
regeneration plate +10 mm / tire +4 mm; critical dimensions; valid
geometry — 0 non-manifold edges, 0 degenerate faces; parts present;
no interpenetration; axle coaxial; OBJ export conformance).
**Gate: PASS.**

Plate volume: v1 64,271 mm³ → crescent outline only 63,462 mm³
(−810) → full v2 62,945 mm³ (boolean cuts −516; the analytic value
for the ideal, untessellated profiles is 517.7 mm³). Tire and axle
volumes are unchanged.

## Verification — comparison loop (Issue #199 harness)

Same 3 ARKit views (frames 120 / 65 / 93), same selection and photo
masks; the v1 baseline run reproduces the values recorded in the
M17-08 results document (IoU 0.687 / 0.725 / 0.659, judged 0.801 /
0.939 / 0.914, render px 4,880 / 5,278 / 5,768 — this run: 0.6872 /
0.7252 / 0.6593, 0.8008 / 0.9390 / 0.9144, 4,880 / 5,278 / 5,768), so
the harness is unchanged. Two ablation
variants attribute the effect: crescent outline only
(`REAR_FEATURES = False`) and slots/holes on the v1 outline
(`REAR_OUTLINE_MODE = "v1"`).

Raw silhouette IoU (256×192 depth grid):

| Variant | f120 front-right | f65 rear-left | f93 rear-right | Mean |
| --- | ---: | ---: | ---: | ---: |
| v1 (maintained) | 0.6872 | 0.7252 | 0.6593 | 0.6906 |
| v2 full (crescent + slots/holes) | 0.6910 | 0.7223 | 0.6569 | 0.6901 |
| ablation: crescent only | 0.6910 | 0.7242 | 0.6606 | 0.6919 |
| ablation: slots/holes on v1 outline | 0.6872 | 0.7234 | 0.6557 | 0.6888 |

Judged-only IoU means: v1 0.8847, v2 full 0.8777, crescent only
0.8802, slots/holes on v1 outline 0.8822. Plate coverage (fraction of
the rendered plate covered by the photo mask) for full v2 improves in
all three views vs v1: 0.786 → 0.793 (f120), 0.792 → 0.796 (f65),
0.798 → 0.806 (f93).

Reading of the numbers:

- The crescent outline alone is neutral to very slightly positive
  (mean +0.0014; +0.0038 in the front view, −0.0010 / +0.0013 in the
  rear views).
- The slots/holes cost a small, consistent amount in the rear views
  on both outlines (−0.002 mean in both cases). At the selected
  cameras (0.34–0.36 m, 256×192 depth grid) the 4.5 mm slot width
  projects to roughly 1.4–2.8 px, so the openings span only a few
  pixels of the comparison grid.
- Net: full v2 changes the mean IoU by −0.0005, with a small
  plate-coverage improvement. Caveat: the records establish no IoU
  noise floor (the per-view centroid offsets of 1–7 px describe
  alignment, not an IoU uncertainty), so neither the small cost of
  the openings nor the small gain of the outline should be read as
  decisive; what the records do establish is that no variant shows a
  large silhouette regression or gain.

## Recommendation (for the lead to act on; nothing adopted here)

**Partial adoption.**

1. Adopt the crescent rear edge into the maintained model in a
   follow-up: it matches the photographs, is gate-clean, and is
   IoU-neutral-to-positive with improved plate coverage.
2. Keep the rear slots/holes in this variant for now. They are real,
   photo-verified features and the top render is visibly closer to
   the real plate, but their dimensions are the least certain
   estimates in the model, they are the only element that moved IoU
   consistently (if marginally) negative, and the openings project
   to only about 1.4–2.8 px on the comparison grid, so the loop's
   reading on features of this size is coarse. Revisit after a
   physical measurement of the slot/hole pattern or a
   higher-resolution comparison.

## Model artefacts (DGX, binaries stay out of git)

Generated on DGX in `~/m17-204/` (2026-12-10): `out-v2/` (v2 model +
renders), `gate-v2.json` (gate record), `cycle-v1/`, `cycle-v2/`,
`cycle-abl-v1outline/`, `cycle-abl-nofeatures/` (comparison records).
SHA-256: `out-v2/model.obj` `d92715be3c6a6b65…`, `gate-v2.json`
`68128ae5fd95cb3e…`, `cycle-v2/comparison.json` `ccc8906ac7246b08…`
(prefixes; full hashes in the DGX directories).

## Reproduction

```bash
# gate (from the repository root, on the DGX Blender environment)
mkdir -p /tmp/run204 && cp scripts/m17_model/build_robot_base_v2.py /tmp/run204/build_model.py
python3 scripts/m17_scorer/score_run.py /tmp/run204 /tmp/run204/gate.json

# comparison cycle for the variant (v1: run_cycle.sh as in M17-08;
# paths below are the ones used for this document's runs on DGX)
~/rr185-run/run-blender.sh --background --python-exit-code 1 \
    --python scripts/m17_compare/render_views.py -- \
    --selection ~/m17-204/cycle-v2/selection.json \
    --base-script scripts/m17_model/build_robot_base_v2.py \
    --out-dir ~/m17-204/cycle-v2
# then photo_mask.py per selected frame and compare.py, as in run_cycle.sh
```

## M17-11 adoption (follow-up, Issue #209)

The partial adoption recommended above has been carried out: the
crescent rear edge — and only the crescent — is now part of the
maintained model `scripts/m17_model/build_robot_base.py`. The port is
the variant's crescent change with the same parameter
(`REAR_CRESCENT_DROP_MM = 3.0` [estimated], Capture A frames 65 / 93)
and the same outline construction; the outline points the ported code
produces are identical to the variant's crescent mode at the base
dimensions and at both scorer perturbations. The rear slots/holes and
the ablation switches were not ported; they remain in
`build_robot_base_v2.py` only.

Re-verification (DGX, Blender 4.0.2 wrapper, 2026-12-10):

- Deterministic gate (repo scorer) on the updated maintained script:
  **PASS**, all 8 sub-checks. The extracted dimensions are identical
  to v1's (all 11 values, including plate length 206.3 mm and the
  +0.25 mm end-gap closure split).
- Comparison loop (base variant, same 3 ARKit views): IoU 0.6910 /
  0.7242 / 0.6606 (frames 120 / 65 / 93), judged-only IoU 0.8008 /
  0.9327 / 0.9070, plate coverage 0.7933 / 0.7966 / 0.8071 — identical
  to the crescent-only ablation record above, so the mean IoU delta
  vs the v1 baseline is +0.0014, as recorded. (The only difference in
  the comparison record is the `model_variant` metadata field the
  harness gained in M17-09.)
- Downstream scripts against the updated base: `build_robot_top.py`
  runs clean with all FIT checks true; `build_mount_example.py` runs
  clean with all FIT checks true and its recorded values unchanged
  (seating patches 320.0 mm² per foot; clearances BatteryBox 18.0 mm,
  ControlBoard 83.5 mm, ConnectorBlock 87.0 mm).

Artefacts on DGX in `~/m17-209/` (`gate.json`, `cycle/`, `top-out/`,
`mount-out/`). SHA-256: `gate.json`
`b95ca583552d37bdc42463eee4e171d3a4dc36ec25b9d9f097f4c2600ad53db8`,
`cycle/comparison.json`
`25a17ffdae16262c93c9964eb60202aacee1e7fb06c6b3f900777477c507ee75`.

Reproduction:

```bash
# gate (from the repository root, on the DGX Blender environment)
mkdir -p /tmp/run209 && cp scripts/m17_model/build_robot_base.py /tmp/run209/build_model.py
python3 scripts/m17_scorer/score_run.py /tmp/run209 /tmp/run209/gate.json

# comparison cycle (base variant), as in M17-08
bash scripts/m17_compare/run_cycle.sh <package.rrcapture> <repo-root> <out-dir> base
```
