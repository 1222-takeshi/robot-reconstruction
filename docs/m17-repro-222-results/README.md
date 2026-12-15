# M17 model generation reproducibility check (Issue #222)

## Question

Does re-running the maintained M17 model generation from identical inputs
reproduce the same outputs? Compared per run: output file hashes, the
dimensions each script prints, and the result of the existing scorer gate.

This record reports **agreement only**. No tolerance, pass line or criterion
was added; the existing gate (`scripts/m17_scorer/`) is unchanged and was run
as is. Number comparison is exact (`==`); any difference would be listed with
its absolute value.

## Method

Tool: `scripts/reproducibility/m17_model_repro.py` (stdlib only; unit tests in
`tests/test_m17_model_repro.py`).

```text
python3 scripts/reproducibility/m17_model_repro.py run --out run1.json
python3 scripts/reproducibility/m17_model_repro.py run --out run2.json
python3 scripts/reproducibility/m17_model_repro.py compare run1.json run2.json \
    --out-json comparison.json --out-md comparison.md
```

Each `run` builds, in a fresh temporary directory, the three maintained
scripts with headless Blender (`--background --python-exit-code 1`), then runs
the unchanged `score_run.py` on a copy of `build_robot_base.py` (the scorer
itself rebuilds the base model and its two perturbations). The two runs were
sequential, a few seconds apart, on the same machine, same Blender wrapper and
same script files (input sha256 identical, recorded in the run records).

| Item | Value |
| --- | --- |
| Targets | `build_robot_base.py`, `build_robot_top.py`, `build_mount_example.py` |
| Blender | 4.0.2, user-space install, `BLENDER_WORKBENCH` renders, CPU only |
| Blender bundled Python | 3.12.3 |
| Tool Python | 3.12.3 |
| OS / arch | Linux / aarch64 |
| Wall time per run | about 6 s (all three targets and the scorer) |
| Resources | no GPU; well under 1 GiB of temporary output (deleted after each run) |

Full per-file hashes and every compared value are in
[`comparison.json`](comparison.json). Hash prefixes below are the first 16 hex
characters.

## Measured result (two runs)

All three builds exited with return code 0 in both runs; the scorer produced a
gate result in both runs.

### Output files (17 files)

| Kind | Byte-identical | Byte-different | Of the different: same decoded content |
| --- | ---: | ---: | ---: |
| `.mtl` | 3 | 0 | – |
| `.obj` | 2 | 1 | 1 (same face set) |
| `.stl` | 2 | 1 | 1 (same triangle set) |
| `.png` | 0 | 8 | 8 (same decoded pixels) |

| Target | File | Run 1 / Run 2 | sha256 (run 1) |
| --- | --- | --- | --- |
| base | `model.mtl` | identical | `e57ec3c300cebab3` |
| base | `model.obj` | identical | `519229bfba3c6101` |
| base | `model.stl` | identical | `8d2b6c47ba0783f3` |
| mount | `mount.mtl` | identical | `a208b327569409ba` |
| mount | `mount.obj` | identical | `46ac0d4d5a35731d` |
| mount | `mount.stl` | identical | `2ab94a37f296456f` |
| top | `model_top.mtl` | identical | `b6e86c988b7fdee3` |
| top | `model_top.obj` | **different** (same face set) | `89b0f977d462333b` / `afa56164185f19de` |
| top | `model_top.stl` | **different** (same triangle set) | `a5a5c9d06a6bc6f8` / `1a503959cc37aa04` |
| all | 8 PNG views | **different** (same decoded pixels) | in `comparison.json` |

- PNG: the only chunks that differ between the two runs are the `tEXt`
  chunks `Date` and `RenderTime` (render timestamp and duration). The pixel
  data (`IDAT`) and all other chunks are identical, and the decoded pixel
  buffers are identical.
- `top` OBJ/STL: the files have the same size (241703 / 309984 bytes) and,
  after canonicalising, the same content. "Same content" here means: for STL,
  the same set of triangles (order and starting vertex ignored; winding,
  exact float coordinates, stored normal and attribute word kept; only the
  80-byte header is ignored); for OBJ, the same set of elements per `o`
  object as vertex coordinates (vertex numbering and element order ignored;
  object name, per-face `usemtl` material, element kind and unreferenced
  vertices kept; normals, UVs, smoothing groups and comments are not part of
  this digest). Only the order of vertices/faces/normals in the file differs.
- This corrects the earlier note that STL/OBJ/MTL regenerate byte-identically:
  that holds for `base` and `mount` here, **not for `top`**.

### Dimensions printed by the scripts (exact comparison)

| Target | Reports compared | Values compared | Different | Max abs diff |
| --- | --- | ---: | ---: | ---: |
| base | `EXTRACTED_JSON` | 11 | 0 | 0.0 |
| mount | `EXTRACTED_JSON`, `FIT_JSON` | 33 | 0 | 0.0 |
| top | `EQUIPMENT_JSON`, `FIT_JSON`, `INTERFERENCE_JSON` | 71 | 0 | 0.0 |

### Existing scorer gate (unchanged)

The gate result dictionary is identical in both runs; every entry is `true`:
`1_rerun_clean`, `2_perturbation`, `3_critical_dims`, `4_valid_geometry`,
`5_parts_present`, `5_no_interpenetration`, `5_axle_coaxial`, `6_obj_export`,
`pass`. All 265 values in the scorer output (reference/value/error per
dimension, perturbation shifts, export checks, per-object geometry statistics,
overlap counts, coaxial offsets) are equal between the runs, difference 0.0.
This record does not add or change any reading of these gate values.

## Supplementary observations (not part of the two-run record)

Made with extra ad-hoc builds using the same scripts (same Blender wrapper,
default settings unless stated), to check whether the `top` difference is a
one-off. Not recorded by the tool. The 15-build counts below were computed
with the first version of the digests (triangle/face sets without stored
normal, attribute word, `usemtl` or unreferenced vertices); an independent
review re-checked the final, stricter digests on 3 further `top` builds
(1 distinct STL digest, 1 distinct OBJ digest, 3 distinct byte hashes for each file) and on the two recorded runs.

| Observation | Result |
| --- | --- |
| `base`, 6 further builds | 1 distinct STL hash, 1 distinct OBJ hash |
| `mount`, 6 further builds | 1 distinct STL hash, 1 distinct OBJ hash |
| `top`, 15 further builds (9 default, 3 with `PYTHONHASHSEED=0`, 3 with Blender `--threads 1`) | 13 distinct STL byte hashes; **1** distinct STL triangle-set digest and **1** distinct OBJ face-set digest |
| PNG views (`base`, 6 builds) | 6 distinct file hashes for `view_top.png` |

Observations: the `top` file order varies from build to build; its content
(under the first-version digests) did not vary in any of the 17 `top` builds (2 + 15).
Fixing the Python hash seed or limiting Blender to one thread did not make
the `top` output byte-stable.

## Not established

- Hypothesis (untested): the order variation in `top` comes from the boolean
  union steps (`union_into` in `build_robot_top.py`, exact solver), which the
  `base` and `mount` scripts use differently or not at all. The cause was not
  isolated; thread count and Python hash seed were ruled out as sole causes
  only.
- Only one machine, one Blender build and sequential runs were tested.
  Agreement across machines, CPU architectures, Blender versions or other
  load conditions is not claimed.
- The scorer's internal builds (base and two perturbations) were not hashed
  individually; only its gate output was compared.
- Digest equality is a canonical-form comparison made by this tool, not a
  geometric tolerance comparison; the digests are exact on the written float
  values.

## Recommendation

For automated byte-level checks of model outputs, treat `base` and `mount`
OBJ/STL/MTL as byte-comparable, `top` OBJ/STL as comparable by the
order-insensitive digest only, and PNG by decoded pixels (or with the `tEXt`
timestamp chunks excluded). This is a reporting convention for this record,
not a new gate.
