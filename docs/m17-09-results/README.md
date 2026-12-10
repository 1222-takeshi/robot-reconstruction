# M17-09 Render-vs-photo comparison, cycle 2 — full model

## What was done

The comparison loop from M17-08 (`scripts/m17_compare/`) gained a
model-variant option and was run a second time against the **full**
model — the base parts plus the plate-top equipment of
`scripts/m17_model/build_robot_top.py` — to measure how much of
cycle 1's largest defect (photo silhouette where the base model
renders nothing, attributed there to the plate-top equipment) the
equipment model explains.

Changes to the harness:

| File | Change |
| --- | --- |
| `compare_logic.py` | Single source of truth for the ID-pass colour table: `PART_ID_COLORS` (channels restricted to `ID_LEVELS` = 0/128/255), `BASE_PARTS` / `FULL_PARTS` / `MODEL_VARIANTS`, `quantize_level`, `decode_id_color` |
| `render_views.py` | `--model-variant {base,full}` (default base) and `--top-script`; one library loader for both model scripts; the built part set is checked against the variant; ID colours come from the shared table; `render_log.json` records the variant |
| `compare.py` | `--model-variant {base,full}`; ID-pass decoding quantizes each channel to `ID_LEVELS` and matches the variant's colour table exactly; `comparison.json` records the variant |
| `run_cycle.sh` | Variant from the 4th argument, else `$MODEL_VARIANT`, else `base`; passes it to the render and compare steps |
| `tests/test_m17_compare.py` | 17 tests (6 new): every ID colour decodes back to its part, colours unique and off-background, legacy base colours preserved, off-table colours decode to None, quantization boundaries, variant part lists |

One rendering detail had to change: Blender's default view transform
tone-maps the flat ID colours (pure green was written as about
(111, 198, 82)), which the old `>= 128` threshold tests happened to
tolerate for the four primary colours but which a three-level colour
table cannot survive. The ID pass is now rendered with the Raw view
transform and dithering off, restored afterwards; the silhouette pass
keeps its original settings.

**Regression check**: before the full run, the base variant was
re-run end to end with the new code. Its `comparison.json` is
identical to cycle 1's in every field except the added
`model_variant` marker, and the selected views are the same frames
(120 / 65 / 93; `selection.json` hash identical to cycle 1).

## Method notes

Same frames, same recorded alignment, same depth-mask method as
cycle 1 (see `docs/m17-08-results/README.md`). The photo masks were
regenerated with the full model's bounding box (z max grows from
33.6 mm — the tire top — to 39.7 mm, the battery box top), but the
mask pixel counts came out **identical in all three views**
(4,894 / 4,021 / 4,281 px): the added bbox slab contained no
additional mask pixels, so cycle 2 is compared against exactly the
same photo silhouettes as cycle 1.

Per-part numbers across cycles are **not** directly comparable for
the base parts: the equipment occludes the plate, so the plate's
visible area shrinks (e.g. #120 BasePlate visible 3,317 → 2,354 px)
and pixels confirmed against the plate in cycle 1 are confirmed
against the equipment in cycle 2 where the equipment stands in
front of it.

## Results

| Frame | IoU cycle 1 | IoU cycle 2 | Δ | IoU (judged) cycle 1 | IoU (judged) cycle 2 | Δ |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 120 | 0.687 | 0.676 | −0.012 | 0.801 | 0.792 | −0.009 |
| 65 | 0.725 | 0.717 | −0.009 | 0.939 | 0.930 | −0.009 |
| 93 | 0.659 | 0.654 | −0.005 | 0.914 | 0.916 | +0.001 |

| Frame | Photo px | Render px c1 → c2 | Render px, no valid depth c1 → c2 | Photo-only px c1 → c2 | Judged render-only px c1 → c2 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 120 | 4,894 | 4,880 → 5,004 | 822 → 867 | 913 → 903 | 77 → 146 |
| 65 | 4,021 | 5,278 → 5,344 | 1,227 → 1,253 | 112 → 112 | 142 → 182 |
| 93 | 4,281 | 5,768 → 5,834 | 1,689 → 1,749 | 288 → 282 | 86 → 86 |

Per-part visible coverage, cycle 2 (photo-confirmed fraction of the
visible rendered part):

| Part | #120 | #65 | #93 |
| --- | ---: | ---: | ---: |
| BasePlate | 0.78 (2,354 px) | 0.72 (2,339 px) | 0.69 (2,327 px) |
| Tire_Left | 0.69 (91 px) | 0.83 (1,013 px) | 0.00 (315 px) |
| Tire_Right | 0.93 (1,240 px) | 0.00 (162 px) | 0.50 (805 px) |
| Axle | not visible | not visible | not visible |
| BatteryBox | 0.75 (1,264 px) | 0.71 (1,521 px) | 0.81 (1,957 px) |
| ControlBoard | 0.00 (42 px) | 1.00 (227 px) | 1.00 (336 px) |
| ConnectorBlock | 0.00 (7 px) | 1.00 (82 px) | 0.91 (88 px) |
| Motor_Left | not visible | not visible | not visible |
| Motor_Right | 1.00 (1 px) | not visible | 1.00 (6 px) |
| Caster | 0.00 (5 px) | not visible | not visible |

## Findings (recorded only; no model changes in this issue)

1. **The cycle-1 top defect did not materially shrink.** Total
   photo-only pixels went 1,313 → 1,297 (−16 px, −1.2 %), and the
   largest model-missing cells are pixel-identical to cycle 1
   (#120 middle-centre 319 px, middle-left 278 px, middle-centre
   260 px; #65 middle-centre 82 px; #93 middle-centre 238 px).
   The modelled equipment does not stand where those photo-only
   regions are. What the equipment mostly does is (a) re-label
   pixels the plate render already covered in cycle 1 — the photo
   mask is a bbox-cropped depth mask, so the equipment's depth
   points were already counted against the plate area behind them —
   and (b) add silhouette above the plate outline, which lands
   largely on pixels with no valid photo depth (unknown-depth
   render px +45 / +26 / +60) or on judged render-only pixels
   (+69 / +40 / 0), which is why the raw IoU slightly decreases.
   Consequence: cycle 1's interpretation of those regions as "the
   plate-top equipment" is **not supported** at the equipment's
   [estimated] placement and size. Remaining candidates, not
   separable from silhouettes alone: the real equipment is larger
   or placed differently than the estimates; photo content inside
   the dilated bbox that is not equipment (cabling; support/floor
   points are known mask inclusions); mask points belonging to the
   robot's far side.
2. **The battery box is broadly where the model puts it**: coverage
   0.71–0.81 with 947–1,580 confirmed px per view. It also produces
   the largest judged model-excess cells in cycle 2 (#120
   middle-left 60 px, #65 middle-left 41 px), i.e. its rendered
   outline extends past the confirmed mask in places — consistent
   with an [estimated] size/position error and with depth dropout
   at its edges; the two are not separable here.
3. **Board and connector are confirmed from the rear views only**:
   coverage 1.00 / 1.00 in #65 and 1.00 / 0.91 in #93, but 0.00 in
   #120, where they are barely visible (42 / 7 px, at the rear of
   the plate behind the battery box from the front-right view) and
   no photo pixel confirms them. No conclusion about their
   placement can be drawn from #120.
4. **Motors and caster are effectively invisible in these views**
   (0–6 visible px; they sit under the plate), and the axle is
   still invisible in all three. This loop, with these views,
   cannot assess them — the same observability limit as cycle 1,
   now covering the under-plate equipment as well.
5. **Far-side tire remains unjudgeable** (Tire_Left 0.00 in #93,
   Tire_Right 0.00 in #65, dominated by unknown-depth pixels);
   near-side tires are unchanged. The bbox height ratios are
   identical to cycle 1 (0.80–0.91), as the tires still set the
   silhouette extremes.

## Re-running the cycle

On DGX (same environment variables as cycle 1):

```bash
bash scripts/m17_compare/run_cycle.sh \
    <Capture A .rrcapture package> <repo-root> ~/m17compare/cycle2 full
```

The 4th argument (or `$MODEL_VARIANT`) selects the variant; use a
separate output directory per variant. Zero human steps after
launch.

## Artefacts

Renders, masks, overlays, `selection.json`, `bbox.json` and
`comparison.json` of cycle 2 stay on DGX under `~/m17compare/cycle2/`
(no binaries in Git). The base-variant regression run is under
`~/m17compare/cycle2-base-check/`. SHA-256 of the key cycle-2
artefacts:

- `comparison.json`: `bf23b2bf622a86a74a84d8d00ccd4fe72165b722799748be0e29e8332df0cdc6`
- `selection.json`: `93c8c943bf5409c2b9a258319b882e463f6a860d14b9793e6500b519cc648111` (identical to cycle 1)
- `bbox.json`: `8857c775e08851456528d40dc748e491aa933186024f6ec8c94c73ed0d8b18c9`
- overlays: #120 `af973f61d8c7d86a1163c2ed7ffb34a69f1d7e954e38de5cd25fd6d4c5683b31`,
  #65 `ae156bb85b741c111f9a2e714f5a7f87fb34bd52e44383a17f025d0af31cba47`,
  #93 `30a5ca311320fc301fecef9c787522a131bfe4b23a07203a9580520577b1ac40`
