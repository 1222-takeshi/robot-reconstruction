# M9-04 independent physical protocol v2 result

Refs #124 / Draft PR #125. Environment: MacBook + iPhone; no WSL.

## Purpose

Exercise real view-dependent occlusion using the unchanged pre-validation
metric, independently of robot Captures A/B. Attempt 1 under protocol v1 remains
INCONCLUSIVE. Only acquisition was revised before this new primary attempt.

## Identity and acquisition

- Protocol v2 pre-capture commit: `f3bf4474ce2acdba0e8db01ba3b67b3489972fd2`.
- Metric source commit: `aab909ccfe9469224ffe72d64e2ea8268c7333ac`.
- Session: `54e6649e-f1b9-45c2-bb4a-bdab47ecc162`.
- SHA-256 of device/export-identical `checksums.sha256`:
  `4b992b4be2c97b49cdc8930b1463463804c764c3f61a0b1d567657fce047d0ff`.
- Static NON-ROBOT scene: cardboard box, separate opaque bag occluder,
  asymmetric printed paper, floor and wall. No physical dimensions assumed.
- Operator confirmed pre-Start A-hidden/B-revealed at least 90° around the
  occluder, objects fixed, and exactly one primary attempt. This is operator
  evidence, not a pose-derived orbit measurement.
- 83 saved frames, all tracking normal; dropped/skipped/interruption 0.
  Session UTC duration 16.523 s; saved-frame AR timestamp span 16.4067 s.
  Actual duration is recorded; the approximately 20 s instruction is not
  converted into a new duration gate or a retake justification.

## Fixed evaluation

All executable validation dependencies and config/test bytes are unchanged
from the metric source commit. Python 3.12.15; raw depth, shipped config and
the documented commands, with per-command stdout/stderr/exit code retained.
Full commands, report digests, config/script hashes and audit identities are
in the [provenance](m9-04-physical-validation-provenance.json).

| Evaluation | Result | Evidence |
| --- | --- | --- |
| verifier | PASS | device listing identical; package read-only and git-ignored |
| v1 | PASS | median pair within-2-cm fraction 0.9676; report-only expectation |
| v2 | PASS | visible consistency 0.997061; contradiction 0.002939 |
| occlusion requirement | satisfied | 2932 / 46148 valid = 0.063535 >= unchanged 0.05 |
| visible support | sufficient | 43216 visible comparisons; 26 supported directed pairs |
| correct / u-mirror / v-flip median absolute residual | discriminated | 2.49 / 39.64 / 67.38 mm |
| transposed pose control | FAIL | visible contradiction 0.6615 |
| alternating forward +5 cm control | FAIL | visible contradiction 0.5300 |

The occlusion fraction is the precommitted metric operational proxy, not
independent ground-truth labels for every point. Some negative residuals occur
on planar surfaces. No post-hoc manually labelled 5 % ROI or new threshold was
introduced. A diagnostic pixel audit reproduces every shipped pair class count.
For source frame 0 box depth pixel (116,56) -> target frame 30 pixel (118,118),
target RGB shows the opaque bag in front: predicted 0.7214 m, observed 0.4536 m,
residual -0.26779 m, correctly OCCLUDED. This is a traceable physical example,
not an exhaustive visibility ground truth.

The 127 contradiction samples were inspected by cluster. The largest group
(75, source frame 80 -> target 20) lies on visible wall/doorframe near the image
edge, with residuals near +2 cm. No material occluded-box-to-CONTRADICTION
evidence was found. Reported optical-axis angle range (maximum 69.57°) does not
measure the occluder-centered orbit; no quantitative orbit claim follows from it.

## Decision and freeze

Independent physical validation **PASS** under the precommitted protocol.
Three read-only perspectives checked scientific validity, geometry/visibility
and reproducibility. Acquisition confirmation and the duration definition are
recorded; no BLOCKING / IMPORTANT findings remain for this freeze record.

Freeze binds the implementation source, script/config hashes, all config
values, T, thresholds, visible support, pair policy, bidirectional semantics,
controls and physical protocol v2 to this capture identity/result. The exact
freeze-record commit is published in #124 before robot evaluation.

After the freeze record is committed, Capture A/B may receive the EXACT SAME
metric/config as RETROSPECTIVE / SUPPLEMENTAL evidence. This physical PASS
alone does not declare M9 GO, dimensional accuracy, robot registration,
mesh/Fusion readiness or permission for WSL reconstruction.
