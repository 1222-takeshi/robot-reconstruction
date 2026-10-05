# M10-05 canonical DA3-BASE result

## Outcome / Project position

#134 / PR #135: Outcome C。実験のProject ResultはSuccess（Quality Gate完了が条件）。
DA3候補のgeometryは成功していない。#133はPartial pilotのまま、全出力NON-CANONICAL。
新32-view実行から独立に得たcanonical evidenceだけを本結論に使用する。
旧Aとの偶然のbyte identityは旧出力のcanonical昇格を意味しない。
#126はOPEN、寸法精度/Fusion品質/A-B合成は本Issue対象外。

## Protocol precommit / integrity

Precommit `c54786bfb02ca7c3ec3be19aae68fed127f0f049`、2026-10-05T00:56:35Z。
Protocol SHA256 `442c65223ae70917661ac53fd716d85da06de03eed371eedd2fb123d14e01bcb`。
First canonical inference開始 `2026-10-05T00:57:11.606794+00:00`。
全4runが同じprotocol/adapter/checkpoint/source hashを記録。追加profiling/tuningなし。
32 viewsはpilot hardwareだけで事前固定。Scientific settingsはprevious precommitとofficial
sourceに由来し、pilot A geometryによる有利なparameter選択は行っていない。
Precommit後、adapter/config/evaluator/baseline/ROIは変更していない。

## Capture A / Capture B

| capture | views | retained points | pose RMS m | sector coverage | baseline ratio | primary total s |
| --- | --- | --- | --- | --- | --- | --- |
| A | 32 | 2,986,885 | 0.125389 | 0.995370 | 1.493054 | 3.473499 |
| B | 32 | 1,933,864 | 0.157021 | 0.930556 | 1.395833 | 2.800068 |

Runtime covers model/checkpoint loading through geometry export; it excludes intake/checkpoint
hash preflight and later manifest serialization. CPU peak is explicitly unavailable.
Allocated VRAM3.418836 GiB、reserved5.095703 GiB、total GPU6,648 MiB、bf16。
Separate preprocessing/model/load/export times and rerun timings are in capture JSON。
Input1920x1440 -> HxW378x504、official upper_bound_resize504、no crop/pad。
Selected reference input index A6/B21（rerun一致）。Input/output order is frozen ascending。

## Common evaluation / Gate results

Unchanged `scripts/m10_evaluate.py`、same pinned same-capture/medium L0 baseline。
Candidate=ARBITRARY_SCALE/CANDIDATE_LOCAL。Evaluator-side camera-centre Umeyama only。
Gate1 PASS: completion/contract/hash/exact input/reproducibility。
Gate2 FAIL both: RMS exceeds fixed0.05m; blind review also fails coherence。
Gate3 numeric criteria met both; spread/smear can inflate sector coverage, so no coherent robot
coverage success is claimed after Gate2 failure。
Gate4 FAIL both: overlapping contours, broad scattering/streak, duplicated/smeared surfaces。
Gate5 N/A: point candidate, no mesh。Gate2/4 failure independently determines Outcome C。
No ranking promotion based on density/runtime/licence。

## Blind review / reproducibility

Anonymous codes frozen before method disclosure: A03/B01 FAIL Gate2/4。
Each capture includes full M10-02 L0/L1 and DA3, all10 deterministic views/slices。
Contact sheet hashes/mapping commitment/verdicts in `blind-review.json`; renders ignored。
Primary/rerun native depth/conf/W2C/K/processed RGB, densePLY and poses are byte-identical.
Evaluation metrics/placement/automatic gates identical; same visual verdict on identical geometry。
No numeric tolerance fallback needed。Exact hashes/timestamps/commands in capture JSON。
To reproduce, each role uses the same adapter arguments except output directory and role label:

```sh
flock -n /tmp/robot-reconstruction-heavy.lock ~/.venvs/da3-base/bin/python scripts/m10_da3_base.py --capture capture-a --role primary --checkpoint /home/mtake/.cache/huggingface/da3-base-f4a6c9b3/model.safetensors --out results/m10/da3-base-m10-05/A-primary
.venv-m10/bin/python scripts/m10_evaluate.py evaluate results/m10/da3-base-m10-05/A-primary/candidate.json --out results/m10/da3-base-m10-05/eval/A-primary
.venv-m10/bin/python scripts/m10_evaluate.py summarize results/m10/da3-base-m10-05/eval/*/result.json docs/m10-02-results/capture-a/arkit-lidar-raw/*.json docs/m10-02-results/capture-b/arkit-lidar-raw/*.json --baselines configs/m10-gate3-baselines-v1.json
```

All four original runs already exist; do not overwrite or rerun as tuning。

## License / research vs commercial status

DA3 code/model Apache-2.0。This establishes a potentially commercially relevant model,
not approval of this complete runtime for proprietary commercial distribution。
Installed metadata inventory is `dependency-license-inventory.json`。
Notably `evo1.37.1` is GPLv3 and is imported by upstream `utils/pose_align.py:18` even when
RGB-only inputs make external pose alignment unused. `plyfile` also records GPLv3 licensing.
`certifi` is MPL2.0; NVIDIA wheels carry
their own licensing; bundled imageio-ffmpeg binary licensing is a separate distribution concern。
Dependency compatibility/distribution obligations are not fully cleared. Commercial usability
ranking remains provisional pending product-specific review; no commercial deployment recommendation。
This does not change reconstruction Outcome C。No dependency removal/fork in this experiment。

## Limitations

B L0 can overestimate coverage from stray/ambiguous LiDAR points and retains its historical blind
Gate4 failure; current review does not overwrite that frozen baseline limitation。
ARKit poses are reference, not metrology ground truth. No dimension/metric-accuracy/Fusion claim。
Only fixed32/default RGB-only DA3-BASE tested; no othervariant or sensor-prior lane。
Frozen point filtering does not remove learned smear or background leakage。

## Tests / artifact safety / PR size

Relevant suite: `.venv-m10/bin/python -m pytest -q tests/test_m10*.py` ->62passed/5skipped。
Scoped ruff check, ruff format --check and git diff --check:PASS。
Repository-wide historical MapAnything untracked test failure remains unrelated:
`results/mapanything/robot-mask-annotation-v1/test_mask_annotation.py:220`, expected
complete_unreviewed vs incomplete; full repository test/lint sweep was not rerun for this PR。
No heavy/private/checkpoint/image/render artifact committed。
One atomic scientific PR: protocol+adapter+tests+compact generated evidence, no split。
Generated result JSON/dependency metadata inflate lines; unrelated changes absent。

## Recommended next step

Evaluate one different reconstruction family: classical SfM/MVS, under a new precommit。
No DA3 tuning lane is recommended or automatically started。

## Manual Project fields

#133 Done/Partial。#134 M10/Experiment/P0、Review then Done/Success after merge。
Project token permissions require manual update。#126 remainsOPEN。

## 目的

Protocol-deviated pilotと分離したclean confirmatory runで、RGB-only DA3-BASEがfixed metric
baselineより有用なrobot geometryを生成するかを、公平で再現可能な条件で判定するため。
