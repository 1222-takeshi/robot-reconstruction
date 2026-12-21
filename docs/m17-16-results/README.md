# M17-16 Combined base+full comparison cycle via run_all_variants.sh — results (Issue #250)

## What was run

The combined comparison wrapper
(`scripts/m17_compare/run_all_variants.sh`, added by PR #248) was run
end-to-end on DGX on 2026-12-21 against the current maintained model.
The repository state used for the run was commit `4ffc8e3` (current
`main` at the time of the run). The wrapper ran both variants through
the unchanged `scripts/m17_compare/run_cycle.sh` into separate output
directories (`base` and `full` under one wrapper output directory) and
printed its side-by-side overall IoU summary, ending with
`ALL_VARIANTS_DONE`.

This is the first recorded end-to-end run of the combined wrapper.
No model, script, alignment, or evaluation criterion was changed for
this record, and no new judgement is made.

## Execution note: GPU contention and the successful attempt

The first four wrapper attempts in this session failed during the
`base` variant render: Blender 4.0.2 segfaulted inside
`libnvidia-eglcore` (`run_cycle.sh` render step). At those times
another process on the same machine was holding about 112 GiB of the
unified memory (about 6 GiB of system memory available), although GPU
utilization read 0% in later attempts. This is the same failure mode
recorded for GPU contention in M17-08 era runs. Waiting for the memory
to be released was tried first (attempts at about 15:23, 15:26, 15:50
and 15:52 JST); the holding process did not release the memory during
the session.

The successful attempt (about 17:13 JST) therefore ran the wrapper
with `EGL_PLATFORM=surfaceless` set in the environment. This changes
only how the OpenGL context for the Workbench render is created; the
wrapper, `run_cycle.sh`, the model scripts, the alignment, and every
evaluation definition are unchanged. The per-frame results below
reproduce the existing `base` and `full` records exactly (see the
consistency section), which is consistent with the context-creation
change not affecting the rendered silhouettes.

## Method and selected views

The alignment (`docs/m16-01-results/result.json`), photo silhouette
method, and greedy farthest-azimuth view selection are unchanged from
M17-08 (`docs/m17-08-results/README.md`). The `base` variant is
`scripts/m17_model/build_robot_base.py`; the `full` variant adds the
plate-top equipment of `scripts/m17_model/build_robot_top.py`.

Selected frames (same selection as previous cycles):

| Frame | Sector |
| ---: | --- |
| 120 | front-right |
| 65 | rear-left |
| 93 | rear-right |

## Results

Overall results per frame:

| Frame | Variant | IoU | IoU (judged only) | Photo px | Render px | Render px with no valid depth |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 120 | base | 0.6910 | 0.8008 | 4894 | 4848 | 790 |
| 65 | base | 0.7242 | 0.9327 | 4021 | 5224 | 1199 |
| 93 | base | 0.6606 | 0.9070 | 4281 | 5676 | 1629 |
| 120 | full | 0.6793 | 0.7919 | 4894 | 4972 | 835 |
| 65 | full | 0.7154 | 0.9239 | 4021 | 5290 | 1225 |
| 93 | full | 0.6551 | 0.9084 | 4281 | 5742 | 1689 |

Wrapper summary (mean over the 3 views, as printed by
`run_all_variants.sh`):

| Variant | IoU | IoU (judged only) | Views |
| --- | ---: | ---: | ---: |
| base | 0.6919 | 0.8802 | 3 |
| full | 0.6833 | 0.8747 | 3 |

Output file checksums (SHA-256, as produced on DGX):

- `base/comparison.json`: `cb3d84ba5a0257b94a063b69586e9bc0562bc98afc5a876f558c392865816114`
- `full/comparison.json`: `b84c75a71cc588e3d659fc46c59e028caf538ce9f3f6644bec367186b416c0c1`

## Consistency with previous records

The per-frame overall IoU values reproduce the existing records
exactly at 4 decimal places, for both variants:

| Frame | Variant | Previous record | This run | Difference |
| ---: | --- | ---: | ---: | ---: |
| 120 | base (M17-12) | 0.6910 | 0.6910 | 0.0000 |
| 65 | base (M17-12) | 0.7242 | 0.7242 | 0.0000 |
| 93 | base (M17-12) | 0.6606 | 0.6606 | 0.0000 |
| 120 | full (M17-13) | 0.6793 | 0.6793 | 0.0000 |
| 65 | full (M17-13) | 0.7154 | 0.7154 | 0.0000 |
| 93 | full (M17-13) | 0.6551 | 0.6551 | 0.0000 |

The judged-only IoU, photo px, render px, and no-valid-depth px
values also match the M17-12 / M17-13 tables frame by frame. The
combined wrapper therefore produces, in one invocation, the same
results as the two separately recorded single-variant cycles.

## Tests

The comparison and index test modules were run on DGX against the
same repository state (`4ffc8e3`) with the comparison workspace
virtualenv (`pytest` is not installed in that virtualenv, so the
`unittest` entry point was used):

- `tests/test_m17_compare.py` and `tests/test_m17_index.py`:
  40 tests, all passed (32 + 8).
