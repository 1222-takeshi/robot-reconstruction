# M9-04 physical validation protocol v2 — pre-capture commitment

Refs [Issue #124](https://github.com/1222-takeshi/robot-reconstruction/issues/124)
and [Draft PR #125](https://github.com/1222-takeshi/robot-reconstruction/pull/125).
Environment: MacBook + iPhone only; no WSL.

## Purpose and history

Validate real view-dependent occlusion in an independent NON-ROBOT scene.
Metric v2 remains pre-validation, **not frozen**. Physical protocol v1 Attempt 1
is permanently **INCONCLUSIVE**: verifier/v1/v2 PASS and both pose controls FAIL,
but occlusion 0.006340991810737034 < the precommitted 0.05 requirement.
Its session UUID, package digest and results are retained in
[provenance](m9-04-physical-validation-provenance.json) and the original
[Issue report](https://github.com/1222-takeshi/robot-reconstruction/issues/124#issuecomment-5977738638).
Small camera motion (median baseline about 9 cm; view angle about 4°) did not
sufficiently instantiate the phenomenon. This was not an operational failure.

The Roadmap Director selected Option 2: version the acquisition protocol before
a new capture, rather than invoke a v1 retake exception. Only acquisition changes.
The original protocol remains in [the capture guide](iphone-capture.md).
Capture A's original v1 FAIL and #123 Partial remain unchanged.

## Locked metric and configuration

Baseline commit: `aab909ccfe9469224ffe72d64e2ea8268c7333ac`.
Full script/config SHA-256 values are in the provenance file.
All executable validation dependencies, tests, config values, T = 0.02 m,
acceptance thresholds, minimum visible support, pair sampling, bidirectional
evaluation, wrong-convention and pose controls are unchanged from that commit.
The independent physical requirement `occluded_fraction_all_valid >= 0.05`
also stays unchanged. Do not alter any of these before the capture or tune them
after its result. A correctness bug requires STOP and a Roadmap decision before
capture; do not silently repair it as part of this protocol change.

## Scene and pre-Start visual check

- NON-ROBOT scene: static floor/table, rigid target box, a **separate opaque
  foreground occluder**, and asymmetric printed paper/text.
- All objects remain completely still throughout the session.
- These are setup checks recorded in the log, not new numerical gates.
  Before Start, visually check Position A: the occluder clearly hides a
  meaningful region of the box.
- Visually check Position B, at least 90° around the occluder: that previously
  hidden region clearly becomes visible. Plan another surface with the reverse
  visibility change (visible to hidden) along the same path.
- If these conditions are absent, **do not Start**. Arrange the scene before
  recording and before any metric evaluation. Record the A/B visual checks in
  the capture log; these are acquisition checks, not measured occlusion fractions.

## Acquisition and attempt policy

- One continuous ARKit session, about 20 seconds; move slowly at least 90°
  around the occluder, with about 90–120° viewpoint change around the target.
  Keep the box, occluder, text and horizontal surface observable. This is not
  a 360° scan. Start hidden, end revealed, with the reverse change elsewhere.
- Exactly **one primary capture attempt** under physical protocol v2.
- A replacement is allowed only for a documented operational failure:
  interruption, tracking failure, app backgrounding, or corrupt/incomplete
  package. Preserve/report every attempt, failure reason and package identity.
  Such a replacement is not an additional metric-based primary attempt.
- PASS / FAIL / INCONCLUSIVE, insufficient motion, or occlusion below 5 %
  never authorizes a retake. Do not capture repeatedly until the requirement is met.
- Export once, verify identity against the device checksum listing digest,
  and preserve the package read-only outside Git. Record session UUID, digest,
  protocol version, attempt number, duration, tracking and dropped/skipped counts.

## Evaluation using the same pre-validation metric

Before running, verify script/config hashes and no executable change relative
to the baseline, including shared helpers. Use the same config without overrides.
Write reports outside the package and retain exit statuses (FAIL is not ERROR).
From repository root, with `package` set to the exported `.rrcapture` and
`report_dir` to a new git-ignored results directory whose parent exists
(the commands refuse to overwrite an existing report directory):

```bash
: "${package:?Set the exported package path}"
: "${report_dir:?Set a new git-ignored report directory}"
mkdir "$report_dir" || exit 1
run_check() {
  local check_name="$1" check_status
  shift
  if "$@" > "$report_dir/$check_name.json" 2> "$report_dir/$check_name.stderr.txt"; then
    check_status=0
  else
    check_status=$?
  fi
  printf '%s\n' "$check_status" > "$report_dir/$check_name.exit-code.txt"
}
run_check verifier python3 scripts/verify_rrcapture.py "$package"
run_check v1 python3 scripts/rrcapture_consistency.py "$package" \
  --config configs/rrcapture-consistency-v1.json
run_check v2 python3 scripts/rrcapture_consistency_v2.py "$package" \
  --config configs/rrcapture-consistency-v2.json
run_check transpose python3 scripts/rrcapture_consistency_v2.py "$package" \
  --config configs/rrcapture-consistency-v2.json --perturb transpose_pose
run_check translation python3 scripts/rrcapture_consistency_v2.py "$package" \
  --config configs/rrcapture-consistency-v2.json --perturb translate_alternate_5cm
```

The unperturbed v2 run includes `control_mirror_u` and `control_flip_v`;
report their existing convention discrimination checks as well as both pose
control outcomes. No separate physical-control implementation or new gate.
Inspect the real visibility changes against the existing per-pair evidence;
do not equate a low pooled contradiction fraction with ground-truth proof
that every occluded surface was classified correctly. The Roadmap-required
material-misclassification check is a separate scientific diagnosis, not an
extra tunable numeric gate: require traceable source/target frame and pixel
identities, RGB/depth/pose evidence that the target surface is physically
occluded, and its residual/classification demonstrating CONTRADICTION rather
than OCCLUDED under the locked semantics. Preserve the evidence and explanation
of its effect on the visibility conclusion. A pooled count alone or visual
suspicion is insufficient to declare this failure; unresolved attribution is
INCONCLUSIVE and requires a Roadmap STOP. Do not relabel the metric's output,
select new cutoffs, or change sampling/config during this diagnosis. The report
contains per-pair aggregates, not pixel records: derive any such audit evidence
from the preserved capture and locked script semantics, recording the input
package digest and exact derivation commands with frame/pixel/residual/label
records. This protocol adds no pixel-level validator or metric change. v1 is reported without a
required outcome; no rewrite of its prior results.

## Decision and freeze

Physical validation PASS requires verifier PASS, at least 5 % real occlusion
evidence, v2 acceptance PASS with its existing support/convention checks, both
pose controls **FAIL**, and no material occlusion-to-contradiction evidence.
An INCONCLUSIVE control is not a successful negative control.

- **INCONCLUSIVE:** valid capture but occlusion < 5 %, insufficient visible
  evidence, or otherwise inconclusive existing checks/controls. STOP for Roadmap
  judgment; no threshold change, retake or robot evaluation.
- **FAIL:** sufficient occlusion but correct geometry fails v2, material
  occluded-surface contradiction evidence, or a negative control PASSes.
  STOP for diagnosis; no tuning. Noise-driven FAIL does not prove capture corruption.
- **ERROR:** implementation/runtime/data error only; retain diagnostics and
  stop. An ERROR is not automatically permission to recapture; only a documented
  operational failure qualifies under the attempt policy.

Only independent physical PASS permits final freeze. Record implementation
commit SHA, script/config SHA-256, physical protocol version/commit, capture
checksum-listing SHA-256, session UUID and result; keep Attempt 1 INCONCLUSIVE.
After freeze only, apply the EXACT SAME frozen metric/config to Capture A and B
as **RETROSPECTIVE / SUPPLEMENTAL**, never independent validation.

Current endpoint: publish this commitment, verify unchanged metric/config,
then **STOP and request the physical capture**. No freeze, M9 GO, A/B
registration, ICP, Sim(3), Umeyama, BA, pose/scale correction, mesh fusion,
reconstruction tools, Fusion evaluation or dimensional-accuracy claim here.
