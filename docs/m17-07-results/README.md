# M17-07 PoC round 2 results — base plate, tires and axle (Issue #194)

## Purpose

Re-run the AI modelling PoC of round 1 (Issue #186) under rubric v2
(`docs/m17-06-rubric-v2/evaluation-rubric-v2.md`) with handout v2
(`docs/m17-06-rubric-v2/handout-v2.md`): same frozen photos (medium
tier, 32 views per capture), same target parts (base plate, tire x2,
axle), arms **C** (Codex), **G** (agy), **L** (Claude Code), 3 runs
each, fresh sessions. Round 2 has no blind dimensions: the two former
blind dimensions are ordinary input dimensions under their pinned
definitions, and tire centre spacing is a consistency check.

## Outcome

**Adoption: arm L (Claude Code).** All three arms are acceptable
under decision rule 1 (gate pass in at least 2 of 3 runs): C 3/3,
G 2/3, L 3/3. All three clear the quality floor (median weighted
score of gate-passing runs at least 60). Among acceptable arms, L
has the lowest cost per accepted model (108 s of wall-clock per
accepted model, against 196 s for C and 784 s for G), so L is
adopted under decision rule 3. The adopted script — the best L run
(L1) — is copied to `scripts/m17_poc/build_model.py`. No hybrid
pipeline was constructed or evaluated, so decision rule 4 does not
apply.

This reverses the round-1 outcome (no adoption, gate 0/3 for every
arm) without loosening any numerical tolerance band: the changes
are the rubric v2
fixes (per-dimension perturbation gate, pinned coaxial axes, pinned
hub definition, plate-top section relation with top-face anchoring,
and the OBJ export gate; v2 also drops the perturbed-model
geometry re-check that the v1 text mentioned but the v1 scorer
never implemented, as recorded in the rubric itself), and every arm now reproduces every input
dimension within band — eight of the ten exactly, the two end gaps
at +0.25 mm as in round 1 — with hub diameter and plate-top height
exact in all 9 runs.

## Batch record

Batch ran on DGX, 2026-12-08 15:01:43–15:43:05 JST, sequential,
unattended, using the round-1 harness adapted to handout v2 and the
v2 brief (hub = outer diameter of the yellow hub disc; plate anchored
by its top face; OBJ in metres with a separate `o` record per part;
same override interface `--plate-length-mm` / `--tire-diameter-mm`).
All 9 runs finished with CLI exit code 0 and produced
`build_model.py`, `NOTES.md` and all five outputs (model.stl,
model.obj, 3 renders). Human interventions: **0** in all runs.
Wall-clock per run (s):

| Arm | run1 | run2 | run3 | total |
| --- | ---: | ---: | ---: | ---: |
| C (Codex) | 199 | 195 | 195 | 589 |
| G (agy) | 483 | 626 | 458 | 1567 |
| L (Claude Code) | 102 | 110 | 113 | 325 |

Repairs inside runs (failed build attempts logged in each run's
NOTES.md): C1 1, C2 2, C3 1; all G and L runs had no failed attempt.
L1 and L3 each made one post-success camera-orientation edit, and L2
one post-success geometry edit (a self-crossing plate outline seen
in its renders); none of these was a failed run. C1 and C3 hit the
Blender 4.0.2 STL-exporter quirk (native operator unavailable) and
switched to the bundled legacy add-on inside the run; those are the
failed attempts counted above for those runs.

## Deterministic gate v2 (per run)

Sub-checks: 1 rerun clean · 2 perturbation regeneration
(per-dimension expected change) · 3 critical dimensions ·
4 valid geometry · 5a parts present · 5b no interpenetration ·
5c axle coaxial (pinned axes) · 6 OBJ export conformance.

| Run | 1 | 2 | 3 | 4 | 5a | 5b | 5c | 6 | Gate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C1 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | PASS |
| C2 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | PASS |
| C3 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | PASS |
| G1 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | PASS |
| G2 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | PASS |
| G3 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ | FAIL |
| L1 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | PASS |
| L2 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | PASS |
| L3 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | PASS |

Gate pass counts: **C 3/3, G 2/3, L 3/3.**

The single failure is G3, sub-check 4: the fixed scorer's geometry
check on the re-imported OBJ reports 25 non-manifold edges on each
tire (all other parts clean; no degenerate faces; volumes positive).
G3's own NOTES.md records that its in-run mesh audit found 70
non-manifold edges per tire, that it applied a fix, and that its
post-fix audit found 0; the scorer's OBJ re-import check still finds 25
per tire in the final script's output. The scorer is the
pre-registered authority, so the run is recorded as failed; the
discrepancy between the run's own audit and the scorer's check is
noted as an observation, not resolved here.

## Dimensional accuracy

Input set (10 dimensions, given to the arms, now including hub
diameter and plate top above axle centre): **all 9 runs pass all 10
dimensions in both bands** (±0.5 mm and ±2%). Eight dimensions are
reproduced with 0.0 mm error in every run; the two end gaps are
+0.25 mm in every run (44.55 / 94.55 extracted vs 44.3 / 94.3 given —
every arm split the handout's 0.5 mm closure discrepancy evenly,
as in round 1).

Consistency checks (errors in mm; reference in brackets):

| Run | hub_diameter (52.0) | plate_top_above_axle (13.2) | tire_centre_spacing (127.2) |
| --- | ---: | ---: | ---: |
| C1 | 0.0 | 0.0 | 0.0 |
| C2 | 0.0 | 0.0 | 0.0 |
| C3 | 0.0 | 0.0 | 0.0 |
| G1 | 0.0 | 0.0 | 0.0 |
| G2 | 0.0 | 0.0 | 0.0 |
| G3 | 0.0 | 0.0 | 0.0 |
| L1 | 0.0 | 0.0 | 0.0 |
| L2 | 0.0 | 0.0 | 0.0 |
| L3 | 0.0 | 0.0 | 0.0 |

Median errors per arm: hub diameter 0.0 (C, G, L); plate top above
axle 0.0 (C, G, L); tire centre spacing 0.0 (C, G, L). Hub diameter
and plate-top height are also gate-3 dimensions in v2; they are
repeated here because they were the round-1 blind misses. In round 1
the hub error was −33.5 to −42.0 mm in all 9 runs and plate-top
missed in 8 of 9 runs (+1.3 to +8.8, one −5.2); with the pinned
definition and the section relation both are exact in all 9 runs.

## Weighted scoring

Failed runs score 0 (G3). Sub-scores for gate-passing runs, per the
rubric's criteria (weights 15 / 30 / 20 / 15 / 10 / 10):

- Dimensional accuracy (30): 30 × (input dimensions passing the
  composite band / 10) = 30 for every passing run.
- Editability (20): 20 for every passing run — all 9 scripts carry
  all 10 input dimensions as named parameters (verified by script
  inspection), gate 2 passed, and the overrides need no code edits.
- Executability (15): 15 − 3 per failed build attempt in the run's
  NOTES.md log.
- Time / cost (10): 10 × (fastest passing run's wall-clock / this
  run's wall-clock); the fastest passing run is L1 at 102 s. Cost is
  wall-clock only (no per-run billing records exist, as in round 1);
  human interventions were 0 in all runs.
- Shape / structure (15) and render-vs-photo review (10): from the
  anonymised cross-review below, applied per arm (representative
  run) to that arm's passing runs.

| Run | Shape | Dim. | Edit. | Exec. | Render | Time | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C1 | 9 | 30 | 20 | 12 | 4 | 5.1 | 80.1 |
| C2 | 9 | 30 | 20 | 9 | 4 | 5.2 | 77.2 |
| C3 | 9 | 30 | 20 | 12 | 4 | 5.2 | 80.2 |
| G1 | 12 | 30 | 20 | 15 | 6 | 2.1 | 85.1 |
| G2 | 12 | 30 | 20 | 15 | 6 | 1.6 | 84.6 |
| G3 | — | — | — | — | — | — | 0 (gate fail) |
| L1 | 12 | 30 | 20 | 15 | 5 | 10.0 | 92.0 |
| L2 | 12 | 30 | 20 | 15 | 5 | 9.3 | 91.3 |
| L3 | 12 | 30 | 20 | 15 | 5 | 9.0 | 91.0 |

Per arm: gate pass rate — C 3/3, G 2/3, L 3/3. Median weighted
score of gate-passing runs — C 80.1, G 84.9, L 91.3 (all above the
floor of 60). Mean over all 3 runs (failures as 0) — C 79.2,
G 56.6, L 91.4. Cost per accepted model (total wall-clock of the
3 scored runs / gate-passing models) — C 196 s, G 784 s, L 108 s.

## Render cross-review

One representative run per arm was reviewed (C3, G1, L1 — all runs
of each arm tie on dimensional misses; within each arm the gate-passing run with
the fewest failed attempts, then the shortest wall-clock, was
chosen). They were relabelled X = C3, Y = G1, Z = L1 and reviewed by
a model different from its author (X by Claude Code, Y and Z by
Codex); reviewers were not told the mapping and saw only the three
standard renders, the run's NOTES.md and five reference photos.

| ID (arm) | Defects | High | Medium | Low | Shape /15 | Render /10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| X (C3) | 12 | 2 | 6 | 4 | 9 | 4 |
| Y (G1) | 5 | 0 | 3 | 2 | 12 | 6 |
| Z (L1) | 7 | 2 | 3 | 2 | 12 | 5 |

Common themes, as in round 1: the plate outline is more rectangular
than the real one (the real rear end flares into crescent wings
beside deep tire cutouts), plate slots/holes are missing, and tire tread is simplified. The
reviewers also counted items that the handout declares out of scope
(motors/gearboxes, caster, battery box and electronics) as defects:
Z's two High severities are both of this kind, while X's two Highs
concern the plate outline and the shallow tire cutouts themselves —
so the render scores are conservative relative to the PoC's actual
scope for Z in particular. All reviewers found the part layout,
wheel placement and proportions broadly consistent (a visual
judgement; the dimensional evidence is the scorer's, above).

## Comparison with round 1

| Item | Round 1 (rubric v1) | Round 2 (rubric v2) |
| --- | --- | --- |
| Gate pass | C 0/3, G 0/3, L 0/3 | C 3/3, G 2/3, L 3/3 |
| Input dimensions | 8/8 in all 9 runs | 10/10 in all 9 runs |
| Hub diameter error | −33.5 to −42.0 (all runs) | 0.0 (all runs) |
| Plate-top error | misses in 8/9 runs | 0.0 (all runs) |
| Tire centre spacing error | 0.0 (all runs) | 0.0 (all runs) |
| OBJ export defects | 3 runs (mm scale; one missing `o` records) | 0 runs |
| Decision | no adoption | adopt L; script in `scripts/m17_poc/` |
| Wall-clock total | C 580 s, G 2615 s, L 399 s | C 589 s, G 1567 s, L 325 s |

## Decision

Per rubric v2 decision rules (unchanged from v1): all three arms
are acceptable (rule 1) and above the quality floor (rule 2);
among them L has the lowest cost per accepted model, so **arm L is
adopted** (rule 3) and its best run's script (L1, weighted 92.0) is
copied to `scripts/m17_poc/build_model.py`. This unblocks Issue
#187 (completing the editable model with the adopted pipeline).

## Deviations and environment notes

- No slot was replaced and no environment fault occurred at the
  CLI level: all three CLIs started and exited 0 in all 9 slots.
- G3's NOTES.md manifold claim disagrees with the fixed scorer
  (see gate section); the scorer's result stands.
- L2's NOTES.md discloses that its override-verification runs wrote
  temporary output to a folder outside the run directory (removed
  afterwards), against the brief's work-inside-the-directory rule.
  The deliverable outputs were produced inside the run directory;
  the deviation is recorded here and does not affect its gate
  result.
- Inside runs, Blender printed EGL fallback warnings; renders were
  still produced (as in round 1).
- This document was independently reviewed against the DGX primary
  records (progress log, score JSONs, NOTES.md, cross-review
  reports) by a model that did not author it; the review's
  corrections (the G3 sub-check attribution in the gate table, the
  "exactly" wording for the end gaps, the scope attribution of the
  cross-review High severities, the representative-selection pool)
  are incorporated above.
- Score JSONs and run artefacts are retained on DGX under
  `~/m17poc2/` (scores/, arm{C,G,L}/run{1,2,3}/, review/); only this
  summary and the adopted script are tracked in Git, per the
  repository's artifact policy.

## Reproduction

```
# on DGX, per run directory (arm C/G/L, run 1..3)
python3 ~/m17poc2/scorer/score_run.py ~/m17poc2/armC/run1 ~/m17poc2/scores/C1.json
# the scorer is byte-identical to scripts/m17_scorer/ in this repository
# (sha256 of the three modules verified against
# scripts/m17_scorer/ at origin/main before the batch);
# its tests are tests/test_m17_scorer.py
```
