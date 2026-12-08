# M17-03 PoC results — base plate, tires and axle (Issue #186)

## Purpose

Compare AI modelling arms end-to-end on the same frozen input pack
(docs/m17-01-input-pack/): part understanding from photos, Blender
script generation, execution, render review and repair. Arms: **C**
(Codex), **G** (agy), **L** (Claude Code), 3 runs each, scored under
the pre-registered rubric v1 (docs/m17-01-input-pack/evaluation-rubric.md).
Blind dimensions were withheld from all arms and used only for scoring.

## Outcome

**No adoption.** No run passed the deterministic gate, so no arm is
acceptable under decision rule 1 (gate pass in at least 2 of 3 runs),
and per decision rule 5 this "no adoption" is itself the PoC result.
The rubric was not loosened retroactively. Weighted scores are 0 for
every run (rubric: a failed run scores 0), so the quality floor and
cost-per-accepted-model are undefined (no accepted models). No arm's
script is adopted into `scripts/m17_poc/`.

The failure is concentrated and informative: all 9 runs reproduced
every given (input-table) dimension within both tolerance bands
(six of eight exactly; the two end gaps are +0.25 mm each, because
the handout table itself does not close: 44.3 + 67.2 + 94.3 = 205.8
against a plate length of 206.3, and every arm split the 0.5 mm
discrepancy evenly), and the misses are
(1) one blind dimension that all arms identified differently from the
measured definition, (2) a second blind dimension estimated from
photos with errors of a few mm, and (3) two scorer-side defects that
make two gate sub-checks unpassable as implemented (findings F1/F2
below). Follow-ups are proposed for rubric v2; none was applied here.

## Batch record

Batch ran on DGX, 2026-12-08 13:23:52–14:23:46 JST, sequential,
unattended. All 9 runs finished with CLI exit code 0 and produced
`build_model.py`, `NOTES.md` and all five outputs
(model.stl, model.obj, 3 renders). Human interventions: **0** in all
runs. Wall-clock per run (s):

| Arm | run1 | run2 | run3 | total |
| --- | ---: | ---: | ---: | ---: |
| C (Codex) | 191 | 181 | 208 | 580 |
| G (agy) | 792 | 865 | 958 | 2615 |
| L (Claude Code) | 143 | 119 | 137 | 399 |

Repairs inside runs (from each run's NOTES.md build log): C1 2 failed
attempts, C3 1 failed attempt; all other runs had no failed attempt.
Eight of the nine runs (all but L2) logged one OBJ-exporter fix cycle
(Blender 4.0.2 emits group names with mesh suffixes instead of clean
object records). L3 needed two geometry edits (spoke joins left
non-manifold edges; a missing face at the rubber–rim union was then
traced and the profile rebuilt). L2's OBJ defect (see below) was not
caught inside the run.

## Deterministic gate (per run)

Sub-checks: 1 rerun clean · 2 perturbation regeneration ·
3 critical dimensions · 4 valid geometry · 5a parts present ·
5b no interpenetration · 5c axle coaxial.

| Run | 1 | 2 | 3 | 4 | 5a | 5b | 5c | Gate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C1 | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✗ | FAIL |
| C2 | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✗ | FAIL |
| C3 | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✗ | FAIL |
| G1 | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✗ | FAIL |
| G2 | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✗ | FAIL |
| G3 | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✗ | FAIL |
| L1 | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✗ | FAIL |
| L2 | ✓ | ✗ | ✗ | ✓ | ✗ | ✓ | – | FAIL |
| L3 | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✗ | FAIL |

Gate pass counts: **C 0/3, G 0/3, L 0/3.**

Notes on sub-checks 2 and 5c: both fail for scorer-side reasons
(findings F1/F2) — gate 2 in all 9 runs (the specific dimensions
flagged differ slightly by arm), gate 5c in the 8 runs where it was
evaluated (absent for L2). They are recorded as failed, per the
pre-registered scorer; the findings below are the evidence for a
rubric v2, not a re-score. For L2, sub-checks 4 and 5b were evaluated
on its single imported mesh (5b with an empty pair map), so they do
not establish per-part validity or clearance for that run.

## Dimensional accuracy

Input table (8 dimensions, given to the arms): **all 9 runs pass all
8 dimensions in both bands** (±0.5 mm and ±2%). Six dimensions are
reproduced with 0.0 mm error; the two end gaps are +0.25 mm in every
run (44.55 / 94.55 extracted vs 44.3 / 94.3 given — the arms split
the handout's 0.5 mm closure discrepancy, see Outcome).

Blind set (3 dimensions, scorer-only), errors in mm
(reference in brackets):

| Run | hub_diameter (52.0) | plate_top_above_axle (13.2) | tire_centre_spacing (127.2) |
| --- | ---: | ---: | ---: |
| C1 | −35.0 | +1.8 | 0.0 |
| C2 | −36.0 | −5.2 | 0.0 |
| C3 | −42.0 | −0.2 ✓ | 0.0 |
| G1 | −36.0 | +3.3 | 0.0 |
| G2 | −34.0 | +2.8 | 0.0 |
| G3 | −34.0 | +1.3 | 0.0 |
| L1 | −36.0 | +8.8 | 0.0 |
| L2 | −33.5 | +4.8 | 0.0 |
| L3 | −34.5 | +1.8 | 0.0 |

Combined pass rates per run: input 8/8, blind 1/3 (C3: 2/3),
combined 9/11 (C3: 10/11), identical for the ±0.5 mm and ±2% bands.

- `tire_centre_spacing` was derived exactly by every arm
  (overall width − tire width), error 0.0 in all 9 runs.
- `plate_top_above_axle` is a photo-estimated height: 8 of 9 runs
  miss the 0.5 mm composite band by +1.3 to +8.8 mm (C2: −5.2).
  Only C3 (−0.2) passes. This is a genuine estimation spread.
- `hub_diameter` was missed by every arm by −33.5 to −42.0 mm:
  all arms modelled the small centre cap/boss (extracted
  10.0–18.5 mm) while the blind reference is the M12-02 measured
  value 52.0 mm. See finding F3.

## Findings (scorer / protocol level)

- **F1 — Gate 2's "other dimensions stay" criterion is geometrically
  unsatisfiable for the end-gap dimensions.** The two
  `plate_end_to_tire_*` dimensions are defined from the plate ends to
  a tire that is fixed at the origin, so changing plate length by
  +10 mm necessarily moves them (verified on C1: 44.55→49.55 and
  94.55→99.55, i.e. +5.0 each for a centred plate), and changing tire
  diameter by +4 mm necessarily moves them by ∓2 mm. Both exceed the
  composite band (≈0.9–1.9 mm). Every arm's perturbation rebuild
  itself succeeded and the perturbed dimension shifted by the
  expected delta within tolerance in all 9 runs (eight length shifts
  exactly +10.0, C2 +9.99999; all diameter shifts exactly +4.0);
  the failure is solely the "others stay" clause. How the gaps move
  depends on the arm's anchoring: most arms lengthen the plate
  symmetrically (+5.0 per gap); L1 anchors the rear end, so only its
  front gap moves (+10). C3's diameter perturbation additionally
  moves its extracted hub diameter (its boss scales with the tire).
  Rubric v2 should either exclude dimensions coupled to the
  perturbed parameter or prescribe their expected coupled shifts.
- **F2 — Gate 5c (coaxial) is evaluated in the wrong axes after OBJ
  re-import.** `gate_check.py` re-imports the exported OBJ with
  Blender's default importer, which rotates the frame (the axle axis
  Y becomes Z). The check then compares centre coordinates on axes
  (X, Z), one of which is the axle axis itself, so it fails all
  8 runs where it is evaluated (not evaluated for L2). Recomputed
  on the axes perpendicular to the imported axle axis, coaxiality
  **passes for all 8 of those runs**. Recorded as failed per the
  pre-registered scorer; the correction is a rubric v2 item.
- **F3 — "Hub" definition mismatch (hypothesis, not re-scored).**
  All three arms independently identified the hub as the ~16–18 mm
  centre boss; an independent render reviewer also described the
  visible boss as ~16–18 mm. The blind reference (52.0 mm, from
  M12-02 E05) evidently denotes a larger feature. The handout only
  said the hub diameter "is one of the dimensions you estimate".
  Rubric v2 should pin the definition with an annotated photo.
  Under rubric v1 the miss stands for all arms equally.
- **L2 OBJ defect (arm-side, genuine).** L2's `model.obj` has no
  object (`o`) records — only four group records with duplicated
  names (`BasePlate_BasePlate`, …) plus an .mtl sidecar — so
  Blender's default import collapses it to a single mesh named
  `model`, and part completeness fails and coaxiality cannot be
  evaluated from its OBJ. Its in-scene extracted dimensions were
  unaffected.
- **OBJ unit inconsistency (observation).** C3, L2 and L3 exported
  the OBJ in millimetre scale while the other six runs used metres.
  The gate checker assumes metres (×1000), so its recorded lengths
  and volumes for those three runs are off by 10³ / 10⁹; the
  scale-invariant checks (manifold counts, positive volume) and the
  corrected centre comparisons are unaffected. A v2 brief should
  fix the OBJ unit explicitly.

## Render cross-review (qualitative appendix)

Per the rubric, weighted scores of gate-failed runs are 0, so this
review does not affect the decision; it is recorded for the next
round. One representative run per arm was reviewed: C3 (uniquely
fewest dimension misses), and G3 / L3 (all G runs and all L runs tie
at two misses; within each arm the run with the smallest
plate-top error was chosen). They were relabelled X = G3, Y = C3,
Z = L3 and reviewed by a model different from its author (X and Z
by Codex, Y by Claude Code); reviewers were not told the mapping.

| ID (arm) | Defects | High | Medium | Low |
| --- | ---: | ---: | ---: | ---: |
| X (G3) | 4 | 1 | 3 | 0 |
| Y (C3) | 10 | 2 | 6 | 2 |
| Z (L3) | 5 | 0 | 4 | 1 |

Common themes across all three: the plate outline is too rectangular
(the real rear end is a broad convex arc flaring beside the wheels;
the front end is gently bowed), plate openings/holes and the 2×2
front screw-head group are missing, tire tread is simplified to ribs
or a smooth band, and hub/rim relief is flattened. All reviewers
found the part layout, wheel placement and proportions broadly
consistent with the given dimensions (one cited the ≈44:94 overhang
ratio explicitly, one the 44.3 / 94.3 mm values; one noted the axle
geometry itself could not be verified from the renders).

## Decision

Per rubric v1 decision rules: no arm passes the gate in ≥2 of 3
runs → no arm is acceptable → **no adoption** (rule 5). No script is
copied to `scripts/m17_poc/`. The PoC's positive result is that the
end-to-end flow works autonomously (9/9 runs, 0 interventions, all
given dimensions within both bands); its blocking items are one blind-dimension
definition (F3), photo-estimation accuracy for an unmeasured height,
and two scorer defects (F1/F2) that must be fixed in rubric v2
before a re-run can be meaningful.

## Deviations and environment notes

- The coordinating agent for this batch stopped mid-run; a finisher
  took over monitoring, scoring and reporting. The batch itself
  (run_all.sh on DGX) was unaffected and completed all 9 slots.
- A first launch of the scoring driver failed because shell
  variables were expanded before reaching the DGX host, producing
  one stray scorer output for a nonexistent path. It consumed no arm
  slot and touched no run directory; scoring was re-run with literal
  paths and produced the 9 score files used here.
- `score_run.py` does not re-run gate checks 4/5 on the perturbed
  models although rubric gate 2 mentions them; gate 2 failed on the
  "others stay" clause for every run regardless (F1).
- No environment faults occurred at the slot/CLI level during the
  arm runs: all three CLIs (codex, agy, claude) started and exited
  0 in all 9 slots. agy runs were markedly slower (792–958 s vs
  119–208 s). Inside runs, Blender printed EGL fallback warnings;
  renders were still produced.
- This document was independently reviewed against the DGX primary
  records (progress log, score JSONs, NOTES.md, outputs) by a model
  that did not author it; the review's corrections (end-gap +0.25 mm
  closure split, L1/C3 perturbation details, L2 OBJ structure, OBJ
  unit list, repair counts) are incorporated above.
- Score JSONs and run artefacts are retained on DGX under
  `~/m17poc/` (scores/, arm{C,G,L}/run{1,2,3}/); only this summary
  is tracked in Git, per the repository's artifact policy.

## Reproduction

```
# on DGX, per run directory (arm C/G/L, run 1..3)
python3 ~/m17poc/scorer/score_run.py ~/m17poc/armC/run1 ~/m17poc/scores/C1.json
# gate geometry check is invoked by score_run.py via
# ~/rr185-run/run-blender.sh --background --python ~/m17poc/scorer/gate_check.py
```
