# M10-05 Quality Gate

Issue #134 / PR #135 / Parent #126。
Outcome C（DA3 geometry失敗）、Project Result Success（科学的問いにdefensible回答）。
#133はPartial pilotとしてclosed、未マージbranchを保持。旧科学outputsはNON-CANONICAL。

## Independent reviews

| perspective | reviewer | BLOCKING | IMPORTANT | verdict |
| --- | --- | --- | --- | --- |
| DA3 model/geometry semantics | /root/da3_source_precommit | 0 | 0 | PASS |
| fairness/arbitrary scale/leakage | /root/da3_deviation_adjudication | 0 | 0 | PASS |
| reproducibility/license/artifact safety | /root/m10_05_blind | 0 | 0 | PASS after licence documentation fix |

Pre-inference source review IMPORTANT: upstream untracked files could escape identity check。
Fixed before precommit: `git status --porcelain` includes untracked files。
Post-inference license IMPORTANT: runtime product-use claims require qualification。
Resolved by157-package metadata inventory, GPLv3 evo/plyfile, MPL2 certifi, NVIDIA/binary caveats,
and explicit provisional commercial status; no full distribution approval claimed。
Re-review PASS; inference/code/scientific conditions unchanged。

## Protocol-integrity review

Question: Are all canonical DA3 scientific decisions demonstrably frozen before first
canonical inference, without using prior #133 A geometry to select favorable parameters?

Model and fairness reviewers answer Yes. Precommit `c54786b` timestamp00:56:35UTC
precedes first00:57:11UTC; all4 logs share adapter/protocol/source/checkpoint/frame identity。
Scientific settings come from previous precommit + official source, tier32 from pilot hardware。
No pilot geometry-driven parameter choice is recorded or present in adapter/protocol。
This review validates documented decision provenance; it does not purport to prove an operator's
unobservable mental state. No BLOCKING protocol-integrity finding remains。

## Blind review

Initial isolated reviewer saw only anonymous sheets, no mapping/source/method docs。
Six codes reviewed, each with all10 fixed views/slices。Verdicts frozen before unblinding。
DA3 A03/B01 both FAIL Gate2/4。Mapping/sheet hashes/verdicts inblind-review.json。
Same native/geometry/pose hashes permit shared frozen verdict for primary/rerun。
Baseline historical B caveat is retained even though current reviewer labelled B03PASS。

## Verification

- Official checkpoint exact repository/revision/size/SHA match for each run。
- 32-frame tier explicitly precommitted; no canonical profiling; exactA/B membership verified。
- Fresh A/B primary+rerun4 runs complete; zero missing checkpoint parameters。
- ARBITRARY_SCALE/CANDIDATE_LOCAL; no ARKit/LiDAR optimization or A/B registration。
- Native arrays/geometry/poses byte-identical per capture; evaluator metrics/placement/gates identical。
- Frozen protocol/adapter/evaluator/baseline/ROI remain identical toprecommit。
- `.venv-m10/bin/python -m pytest -q tests/test_m10*.py`:62 passed,5 skipped。
- `.venv-m10/bin/ruff check scripts/m10_da3_base.py tests/test_m10_da3_base.py`:PASS。
- `.venv-m10/bin/ruff format --check scripts/m10_da3_base.py tests/test_m10_da3_base.py`:PASS。
- `git diff --check`:PASS。
- Compact result JSON parsing/artifact digest verification:PASS。
- No image/depth/cloud/mesh/checkpoint/render/capture/raw-data committed。
- Known historical untracked MapAnything test failure is unrelated; full-repository suite not rerun。

## PR size / controlled merge

One coherent scientific concern。Code+tests+protocol+source docs necessarily coupled。
Most additional lines are mechanical environment/compact result provenance inventories。
Over500lines evaluated explicitly: no split; splitting precommit fromresult evidence would hinder
scientific traceability, and no independent feature or unrelated cleanup is included。
PASS for code Quality Gate and scientific completion; eligible for Ready + squash merge。
Do not merge the archived#133 branch。Keep#126OPEN。
