# M9-04 frozen v2 retrospective evidence and M9 decision

Refs #124 / Parent #118. MacBook only; no WSL workload was run.

## Purpose and chronology

Apply the EXACT SAME independently validated/frozen metric to robot Captures
A/B, then decide whether the capture pipeline supports downstream experiments.
These captures are **RETROSPECTIVE / SUPPLEMENTAL**, not independent validation:
A motivated v2 and B is the same robot captured after A's v1 failure.

Physical protocol v2 independently PASSED; freeze record commit
`8564acbd2b4eab84ee6dc19854c8ae0aac063e52` was pushed and
[published in #124](https://github.com/1222-takeshi/robot-reconstruction/issues/124#issuecomment-5978015107)
before either robot v2 run. The physical provenance is an immutable snapshot
of the freeze-time state; its statement that A/B were not yet evaluated is
historical. This document and [result manifest](m9-04-retrospective-results.json)
record the subsequent evaluation.

Implementation `aab909c`, v2 config SHA-256 `b480f6ec…` and all executable
dependencies remain byte-identical. Python 3.12.15, raw depth, shipped config,
same thresholds/support/pair policy/directions. Both packages are read-only;
commands, report digests and full capture identities are in the manifest.
Raw imagery, point clouds, diagnostic scripts/plots and full reports stay
outside Git. No cross-capture A/B coordinate overlay or registration was performed.

## Results

| Evidence | Capture A: normal robot | Capture B: upside-down robot |
| --- | --- | --- |
| session prefix | b4a417d5 | 423dca5c |
| saved frames / AR span | 420 / 83.80 s | 370 / 73.81 s |
| tracking normal / dropped / skipped | 420 / 0 / 0 | 370 / 0 / 0 |
| verifier / frozen v2 | PASS / PASS | PASS / PASS |
| supported directed pairs | 122 (4 unsupported excluded by fixed policy) | 113 (4 unsupported excluded by fixed policy) |
| visible comparisons | 83146 | 78242 |
| visible contradiction | 2.561% | 1.630% |
| OCCLUDED / valid | 13.910% | 14.268% |
| correct / u-mirror / v-flip median absolute residual | 5.20 / 83.92 / 37.34 mm | 4.41 / 113.62 / 61.97 mm |
| horizontal/plane checks | all PASS | all PASS |
| endpoint diagnostic visible contradiction (report-only) | 0.866% | 18.140% |
| endpoint visible / valid-attempted fraction | 8086 / 49.88% | 1527 / 15.83% |

Original A v1 **FAIL** (0.846153846 < unchanged 0.90), #123 **Partial**, and
physical protocol v1 Attempt 1 **INCONCLUSIVE** remain permanently recorded.
v2 PASS does not rewrite them; the v1/v2 fractions have different denominators.

## Diagnostic exceptions retained

A's worst supported pair (target 335 <- source 320) has 32.49% visible
contradiction, 206 samples. Exact pixel audit and RGB overlays place these
samples on a distant background wall/image edge (depth about 1.6–2.0 m),
not the robot. This is a local background inconsistency, not proof of robot
corruption. It remains in the pooled result and is not tuned or removed.

B's first/last frames show different robot sides; camera centers differ by
about 31 cm and optical axes by about 58°. The endpoint diagnostic is not
a matched-view loop closure: only 1527 visible comparisons, 49.64% occluded,
15.83% valid/attempted. Its 277 contradictions include large depth jumps near
seat/chassis/wire silhouettes projecting to background. Review found no
coherent displacement of the central robot body, but **B loop closure remains
unverified**. The 18.14% value is neither suppressed nor converted into a new
gate. No favorable replacement endpoint pairs were selected for acceptance.

These audits do not exhaustively prove all surfaces or rule out every drift.
Known weak sensitivity to lateral translation, localized corruption and slow
drift remains part of the frozen metric's documented operating envelope.

## M9 decision and next boundary

**M9 GO: continuous ARKit capture pipeline may be used for downstream
per-capture reconstruction experiments.** Synthetic and independent physical
validation PASS, convention/pose controls discriminate, and frozen A/B are
coherent under the fixed gate. Reviewed exceptions do not establish material
robot coordinate corruption or major drift. Three read-only perspectives
support this bounded interpretation; B's unmatched endpoints provide no
quantitative bound on loop drift.

GO does not imply dimensional accuracy, full robot geometry, A/B alignment,
mesh quality, Fusion suitability or metrology-grade scanning. Next work is a
separately scoped Reconstruction Strategy Bake-off using A/B independently,
with coverage/noise/metric behavior/completeness/runtime/VRAM/meshability
comparison. That work starts only under an explicit **【WSLで作業】** instruction.
Registration/full fusion follows per-capture quality assessment. No such
reconstruction, registration, fusion or WSL work is implemented here.
