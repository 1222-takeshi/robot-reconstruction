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
| `compare.py` | `--model-variant {base,full}`; ID-pass decoding quantizes each channel to `ID_LEVELS` and matches the variant's colour table exactly; `comparison.json` records the variant; refuses to compare renders whose `render_log.json` does not record the matching variant (see below) |
| `run_cycle.sh` | Variant from the 4th argument, else `$MODEL_VARIANT`, else `base`; passes it to the render and compare steps |
| `tests/test_m17_compare.py` | 23 tests (12 new): every ID colour decodes back to its part, colours unique and off-background, legacy base colours preserved, off-table colours decode to None, quantization boundaries, variant part lists, the production `decode_id_pass` on a synthetic PNG (skipped without numpy/Pillow), and the `render_log` guard (matching / legacy / mismatched / missing log) |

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

The archived cycle-1 renders themselves are **not** re-comparable
with the new decoder: their ID passes were written tone-mapped, so
their colours quantize to no part and would silently lose pixels
(e.g. every tire pixel). `compare.py` therefore checks
`render_log.json` first and refuses a directory whose log does not
record the requested variant, with a message to re-render;
`run_cycle.sh` always renders before comparing, so the normal flow
is unaffected.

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
| 120 | 0.6872 | 0.6756 | −0.012 | 0.8008 | 0.7919 | −0.009 |
| 65 | 0.7252 | 0.7165 | −0.009 | 0.9390 | 0.9300 | −0.009 |
| 93 | 0.6593 | 0.6539 | −0.005 | 0.9144 | 0.9157 | +0.001 |

| Frame | Photo px | Render px c1 → c2 | Render px, no valid depth c1 → c2 | Photo-only px c1 → c2 | Judged render-only px c1 → c2 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 120 | 4,894 | 4,880 → 5,004 | 822 → 867 | 913 → 903 | 77 → 146 |
| 65 | 4,021 | 5,278 → 5,344 | 1,227 → 1,253 | 112 → 112 | 142 → 182 |
| 93 | 4,281 | 5,768 → 5,834 | 1,689 → 1,749 | 288 → 282 | 86 → 86 |

Per-part visible coverage, cycle 2. Coverage is the fraction of a
part's visible rendered pixels that overlap the photo mask. It is
an overlap measure only: it does not establish that the photo
pixels at those locations belong to that part (the same caveat as
cycle 1).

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

## Correction (2026-12-10, Issue #210)

Cycle 2 above was run with the control board and the connector
block placed on the rear plate section. Direct inspection of
Capture A frames 65 / 93 / 120 under Issue #210 shows both parts
sit on the front (long) section; the placement in
`build_robot_top.py` has been corrected and this cycle re-run.
Finding 3's reading is superseded: with the corrected placement,
frame #120 shows the board at 247 visible px with coverage 1.00
(was 42 px / 0.00) and the connector at 62 px / 1.00 (was 7 px /
0.00), while overall IoU is essentially unchanged (frame 120:
0.6756 → 0.6758; frames 65 / 93 identical to three decimals at
0.7165 / 0.6539). The rear-view board coverage of 1.00 recorded
above was an artefact of the overlap-only measure (coverage does
not identify which part a photo pixel belongs to); corrected, it
reads 0.74 / 0.67 in the rear views. Full record:
docs/m17-11-results/README.md.

## Findings (recorded only; no model changes in this issue)

1. **The cycle-1 top defect did not materially shrink.** Total
   photo-only pixels went 1,313 → 1,297 (−16 px, −1.2 %), and the
   photo-only counts of the largest model-missing cells are
   identical to cycle 1 (#120 middle-centre 319 px, middle-left
   278 px, middle-centre 260 px; #65 middle-centre 82 px;
   #93 middle-centre 238 px) — the cells themselves are not
   unchanged (e.g. judged render-only pixels in #120's
   middle-centre cell rose 1 → 5), but the missing photo area did
   not move. The modelled equipment does not stand where those
   photo-only regions are. What the equipment mostly does is
   (a) re-label pixels that overlapped the plate's rendered
   projection in cycle 1 — the photo mask is a bbox-cropped depth
   mask, so depth points in the equipment region were already
   counted against the plate area behind them (which physical
   part supplied those depth points is not identified by the
   mask) — and (b) add silhouette above the plate outline, which
   lands largely on pixels with no valid photo depth
   (unknown-depth render px +45 / +26 / +60) or on judged
   render-only pixels (+69 / +40 / 0), which is why the raw IoU
   slightly decreases.
   Consequence: cycle 1's interpretation of those regions as "the
   plate-top equipment" is **not supported** at the equipment's
   [estimated] placement and size. Remaining candidates, not
   separable from silhouettes alone: the real equipment is larger
   or placed differently than the estimates; photo content inside
   the dilated bbox that is not equipment (cabling; support/floor
   points are known mask inclusions); mask points belonging to the
   robot's far side.
2. **The battery box's rendered silhouette broadly overlaps the
   photo mask**: coverage 0.71–0.81, i.e. 947 / 1,082 / 1,579 of
   its visible rendered pixels overlap the mask per view. As with
   every part, coverage measures overlap with the depth mask; it
   does not identify the photo pixels as battery-box pixels. The
   box also dominates the largest judged model-excess cells in
   #120 and #65 (cells of 60 and 41 judged render-only px, of
   which 56 and 39 px are attributed to the box; the largest such
   cell in #93 is the BasePlate's, 44 px), i.e. its rendered
   outline extends past the mask in places — consistent with an
   [estimated] size/position error and with depth dropout at its
   edges; the two are not separable here.
3. **Board and connector overlap the mask strongly from the rear
   views only**: coverage 1.00 / 1.00 in #65 and 1.00 / 0.91 in
   #93, but 0.00 in #120, where they are barely visible (42 / 7
   px, at the rear of the plate behind the battery box from the
   front-right view) and no mask pixel overlaps them. No
   conclusion about their placement can be drawn from #120.
4. **Motors and caster are effectively invisible in these views**
   (0–6 visible px; they sit under the plate), and the axle is
   still invisible in all three. This loop, with these views,
   cannot assess them — the same observability limit as cycle 1,
   now covering the under-plate equipment as well.
5. **Far-side tire remains mostly unjudgeable** (Tire_Left 0.00
   in #93, Tire_Right 0.00 in #65): most of its visible pixels
   have no valid depth, and the judged minority — 21 of 315 px
   in #93, 52 of 162 px in #65, all render-only — shows no
   overlap either, but is too small to separate a placement
   error from mask dropout. Near-side tires are unchanged. The
   bbox height ratios are identical to cycle 1 (0.80–0.91), as
   the tires still set the silhouette extremes.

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
