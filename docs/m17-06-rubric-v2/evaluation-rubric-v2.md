# M17-06 Evaluation rubric v2 — AI CAD Modeling PoC

Version 2 (Issue #193), registered after PoC round 1 (Issue #186) and
applying only to runs started after this registration. Rubric v1
(`docs/m17-01-input-pack/evaluation-rubric.md`) and the round-1 results
recorded under it (`docs/m17-03-results/README.md`) are **not changed**
by this version: no round-1 result is re-scored, and the round-1
decision (no adoption) stands. Appendix A is a re-analysis of round 1
under the corrected scorer logic, published for planning the re-run;
it does not alter any round-1 gate result or the decision.

Modelling inputs for round 2 are handout v2
(`docs/m17-06-rubric-v2/handout-v2.md`), which supersedes the v1
handout tables.

## What changed, and why

| # | Change | Reason (round-1 evidence) |
| --- | --- | --- |
| F1 | Gate 2 (perturbation) is judged per dimension with expected coupled shifts (table below) instead of "every other dimension stays" | The end-gap dimensions are geometrically linked to both perturbed parameters, so the v1 clause was unsatisfiable: it failed all 9 runs although every run's perturbed dimension shifted by the expected delta and the rebuilds were clean |
| F2 | Gate 5c (coaxial) axis definition fixed and pinned in the scorer, with a regression test | The v1 scorer compared centres on axes (X, Z) of the OBJ-re-imported frame, one of which is the axle axis itself; it failed all 8 runs where it was evaluated. On the correct axes all 8 pass (Appendix A) |
| F3 | Hub diameter definition pinned in handout v2; hub becomes an input dimension in round 2 | All 9 runs modelled the centre boss (10.0–18.5 mm) against the measured 52.0 mm, because the v1 handout never said which feature "hub diameter" denotes. The M12-02 record defines it as the outer diameter of the yellow hub disc (see handout v2 for the record, its limits, and the v2 identification convention) |
| P1 | Plate-top relation given explicitly in handout v2; plate anchored by its top face | 8 of 9 runs missed `plate_top_above_axle` (analysis below) |
| E1 | OBJ export requirements are explicit gate items (new gate 6) | Round 1: three runs exported the OBJ at millimetre scale while the checker assumed metres; one run (L2) had no `o` records, collapsing part completeness and making coaxiality unevaluable from its OBJ |
| B1 | Round 2 has **no blind dimensions**; two round-1 blind values become input dimensions and the third becomes a consistency check | All three round-1 blind values are now public (below) |

## Deterministic gate v2 (per run, evaluated before weighted scoring)

A run passes the gate only if **all** of the following hold.
Sub-checks 1, 3 (input set), 4 and 5a/5b are as in v1 unless stated.

1. **Rerun clean.** The generation script reruns cleanly from scratch
   (no manual steps). *(Unchanged.)*
2. **Perturbation regeneration, per-dimension expected change.** The
   two pre-registered parameter changes (plate length +10 mm; tire
   diameter +4 mm) are applied one at a time, each starting from the
   base parameter table. For each perturbation the script must rebuild
   cleanly, the perturbed dimension must shift by the expected delta
   within max(±0.5 mm, ±2% of the delta), and every other dimension
   must satisfy its row in this table (band = the composite band
   max(±0.5 mm, ±2%) of the dimension's base value):

   | Perturbation | Dimension | Expected change |
   | --- | --- | --- |
   | plate length +10 | plate_length | +10 (perturbed dimension) |
   | | plate_end_to_tire_rear, plate_end_to_tire_front | linked: each shift in [−0.5, +10.5] mm and the two shifts sum to +10 ± 1.0 mm. The split is free because it depends on the script's plate anchoring (centred: +5/+5; rear-anchored: 0/+10; front-anchored: +10/0 are all valid) |
   | | all other dimensions | stay within band of base |
   | tire diameter +4 | tire_diameter | +4 (perturbed dimension) |
   | | plate_end_to_tire_rear, plate_end_to_tire_front | linked: each shift −2.0 ± 0.5 mm (the tire radius grows 2 mm toward each plate end) |
   | | hub_diameter | **not linked**: the hub disc is an independent measured dimension; it must stay within band of base. Parametrising it as a fraction of the tire diameter fails this row |
   | | all other dimensions | stay within band of base |

   A missing or unextractable dimension fails the row it belongs to.
   *Clarification against v1:* v1's rubric text also required gate
   checks 4 and 5 to pass on the perturbed models; the v1 scorer never
   implemented that, and v2 removes the requirement — geometry and
   part checks are evaluated on the base model (checks 4/5 below).
   The v2 text and the v2 scorer agree on this point.
3. **Critical dimensions.** Every dimension in the handout v2 table —
   now including hub diameter (52.0, pinned definition) and plate top
   above axle centre (13.2) as ordinary input dimensions — extracted
   programmatically from the produced model in the pack's coordinate
   frame and units (mm), lies within the composite band
   max(±0.5 mm, ±2%) of its reference value. A missing or
   unextractable dimension is a miss. The one consistency check
   (tire centre spacing, section B1) is extracted and reported
   alongside, but it is **not** a gate dimension: it is implied by the
   overall-width and tire-width inputs, and gating on it separately
   could fail a model whose gated dimensions all pass, because its
   band is narrower than the combination of theirs. The same applies
   inside gate 2, where its shifts are reported but not gated.
4. **Valid geometry.** Watertight/manifold solids, positive volume
   and no degenerate faces for every part. (The v1 text also listed
   "no self-intersections", but the tooling has never checked
   self-intersection — in v1 or here; v2 states what is actually
   checked rather than inheriting the claim.)
5. **Part completeness and assembly.** *(5a/5b unchanged; 5c fixed.)*
   - 5a: the three named parts are present as separate objects
     (plate x1, tire x2, axle x1) — see also gate 6.
   - 5b: no two parts interpenetrate (axle–tire overlap at the coaxial
     joint is recorded and assessed via 5c, as in v1).
   - 5c **coaxial, axis definition pinned.** The OBJ file frame is the
     pack frame (X plate-long, Y axle, Z up; metres). The scorer
     re-imports the OBJ with Blender's importer pinned to forward
     −Z / up Y (the property names differ by Blender version —
     `forward_axis`/`up_axis` in 4.0.2, `axis_forward`/`axis_up` in
     others; the scorer sets whichever the running Blender exposes),
     which maps an OBJ vertex
     (x, y, z) to imported coordinates (x, −z, y). In the imported
     frame the axle axis is therefore **Z**, and coaxiality compares
     the tire and axle centres on the two axes perpendicular to the
     axle — imported **X and Y** — within 0.5 mm. Comparing any pair
     that includes imported Z is the round-1 bug (F2) and is covered
     by a regression test in `tests/test_m17_scorer.py`, which builds
     a synthetic OBJ assembly whose tire centres differ only along
     the axle: the corrected check passes it and the v1 (X, Z)
     comparison fails it.
6. **Export conformance (new).** The exported OBJ is in metres (the
   vertex span along the axle direction is within 15% of the overall
   width 151.8 mm — a millimetre-scale file is 1000x off and fails),
   and it contains a separate `o` record per part named `BasePlate`,
   `Tire_Left`, `Tire_Right`, `Axle`.

## B1. Blind dimensions: none in round 2

The round-1 blind set is public since the round-1 results were
recorded, so it cannot be blind again:

| Dimension | Value (mm) | Round-2 status |
| --- | ---: | --- |
| hub_diameter | 52.0 | input dimension (handout v2, pinned definition); gate 3 |
| plate_top_above_axle | 13.2 | input dimension (handout v2, section relation); gate 3 |
| tire_centre_spacing | 127.2 | consistency check: implied by the overall-width and tire-width inputs; reported, not an independent target |

No other measured value can serve as a round-2 blind dimension. Every
value in the M12-01 / M12-02 / M16-02 records was either in the
round-1 handout (tire diameter and width, overall width, plate width
and length, both end gaps, hub face spacing), in the round-1 blind set
(above), or is derived from those (the floor-to-plate-top mean
46.8 mm is the same measurement as plate_top_above_axle; the
reference-sketch parameters are arithmetic combinations of the same
inputs). The one remaining non-handout reading, the direct tire-centre
spacing D08 = 128.7 mm, is not independent (it measures the same
quantity as the derived 127.2 mm, with a −1.5 mm consistency
difference that the M16-02 record attributes to measurement
uncertainty), so using it as a blind target would penalise models for
a discrepancy inside the measurement record itself; it is recorded in
handout v2 for transparency instead. **Round-2 scoring therefore
relies on input fidelity (gate 3, including the two formerly blind
dimensions under their pinned definitions), the perturbation gate,
the export gate, and the render cross-review.**

## P1. Why plate_top_above_axle missed in 8 of 9 runs

Round-1 errors (mm): C +1.8 / −5.2 / −0.2 (pass), G +3.3 / +2.8 / +1.3,
L +8.8 / +4.8 / +1.8 — seven of the eight misses are positive. The
dimension was blind, so arms estimated the plate's Z position from
photos; but the spread is not pure estimation noise:

- **Thickness coupling.** Plate thickness is unknown (the v1 handout
  made it a free parameter). A script that positions the plate by its
  bottom face or its centre converts its thickness guess directly
  into a top-face error of the same size; only a top-anchored script
  is immune. The predominantly positive errors are consistent with
  bottom/centre anchoring plus a thickness guess (plate placed one
  guessed-thickness too high).
- **No section relation.** Nothing in the v1 inputs related the plate
  to the axle vertically; the only vertical anchor available to an arm
  was the tire (floor → axle centre = one radius), and the
  floor-to-plate-top side of the relation was withheld as the blind
  value itself.

Handout v2 therefore gives the full relation (floor-to-plate-top
46.8 mm, tire radius 33.6 mm, plate top = axle centre + 13.2 mm,
± about 1 mm including tire deflection) and prescribes top-face
anchoring; the dimension is scored as an input dimension in round 2
and retained as a consistency check against its own derivation.

## F3 note. The hub comparison in round 1 was definition-limited

The M12-02 record does define the measured feature — E05 is "the
outer diameter of the yellow hub disc" — so 52.0 mm is that disc's
outer diameter. But the record carries no annotated photo, the
returned readings merge left and right, and the round-1 handout (the
only document the arms saw) said nothing about the hub beyond listing
it as withheld/estimated. The arms' unanimous choice of the centre
boss was therefore a definition failure of the handout, not evidence
about the arms' measurement ability. Handout v2 pins the definition
with a text annotation and states the v2 identification convention
(largest circular outline of the yellow disc; the centre boss is not
the hub). Under rubric v1 the round-1 hub miss stands for all arms;
under v2 the dimension is an input, judged by gate 3.

## Weighted scoring and decision rule

Unchanged from v1 (weights 15 / 30 / 20 / 15 / 10 / 10; quality floor
60; adoption requires gate passes in at least 2 of 3 runs and the
lowest cost per accepted model; a hybrid pipeline must beat every
single arm by at least 5 points with no regression on dimensional
accuracy or editability; "no adoption" is a valid recorded outcome).
Dimensional-accuracy reporting in round 2 separates the input set
(which now includes the two formerly blind dimensions) from the
consistency checks; there is no blind set to report.

## Appendix A. Re-analysis of round 1 under the corrected scorer (not a re-score)

The round-1 run artefacts on DGX (`~/m17poc/arm{C,G,L}/run{1,2,3}`)
were re-analysed with the corrected v2 scorer
(`scripts/m17_scorer/`, same run scripts, same reference values) on
2026-12-08. This is a re-analysis only: the recorded round-1 gate
results and the no-adoption decision are unchanged.

| Run | Gate 2 (v1: all ✗) | Gate 5c (v1: all ✗ where evaluated) | Gate 6 (new; informational) |
| --- | --- | --- | --- |
| C1 | ✓ | ✓ | ✓ |
| C2 | ✓ | ✓ | ✓ |
| C3 | ✗ | ✓ | ✗ (unit: mm-scale OBJ) |
| G1 | ✓ | ✓ | ✓ |
| G2 | ✓ | ✓ | ✓ |
| G3 | ✓ | ✓ | ✓ |
| L1 | ✓ | ✓ | ✓ |
| L2 | ✓ | not evaluable | ✗ (unit and no `o` records) |
| L3 | ✓ | ✓ | ✗ (unit: mm-scale OBJ) |

- **Gate 2 under the corrected logic passes 8 of 9 runs.** The one
  failure is genuine under v2: in C3, the tire-diameter perturbation
  also moves the extracted hub diameter (its boss is parametrised
  from the tire), and hub diameter is an independent dimension that
  must stay. All other runs satisfy the expected coupled shifts,
  including L1's rear-anchored split (0 / +10).
- **Gate 5c passes in all 8 runs where it can be evaluated**, as the
  round-1 finding F2 predicted. For L2 it remains unevaluable: its
  OBJ has no per-part objects, so there are no tire/axle centres to
  compare (the v2 scorer records this as a missing-part failure).
- **Gate 6 (new in v2) would have failed exactly the three runs the
  round-1 record flagged** for millimetre-scale OBJ export (C3, L2,
  L3) and L2's missing `o` records — the export gate detects the
  defects it was designed from.
- **Gate 3 still fails for all 9 runs** (hub diameter in every run;
  plate-top height in 8 of 9), and gates 4 / 5a / 5b are unchanged
  (5a fails only for L2). So even under the corrected scorer no
  round-1 run would pass the full gate: the re-analysis removes the
  two scorer-side blocks, it does not manufacture an adoption.

## Appendix B. What this version does not do

- It does not change any round-1 gate result, score, or the round-1
  decision (no adoption under v1).
- It does not relax any tolerance: all bands are the v1 composite
  band; gate 2's linked-dimension rows replace an unsatisfiable
  clause with the geometrically required expected changes, at the
  same band widths.
- It takes no new physical measurement. The hub definition and the
  plate-top relation are taken from the existing M12-02 and M16-02
  records.
