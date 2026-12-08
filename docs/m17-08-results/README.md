# M17-08 Render-vs-photo comparison loop — results

## What was built

`scripts/m17_compare/` — a fully automated cycle that renders the
current model (`scripts/m17_model/build_robot_base.py`) from real
ARKit camera poses of Capture A and compares the silhouettes:

| File | Role |
| --- | --- |
| `alignment.py` | ARKit world <-> robot frame transforms (recorded M16-01 alignment), depth unprojection (repo convention) |
| `list_frames.py` | Lists every Capture A frame with its pose in the robot frame; deterministically selects views by pose geometry |
| `render_views.py` | Blender: builds the current model, renders whole-robot and per-part silhouettes from the selected poses |
| `photo_mask.py` | Photo silhouette from ARKit depth (method below) |
| `compare.py` | IoU, per-part indicators, defect list, overlay images |
| `compare_logic.py` | Pure-stdlib logic shared by the tools and the tests |
| `run_cycle.sh` | One-command driver: select -> render -> mask -> compare |

Tests: `tests/test_m17_compare.py` (7 tests, stdlib unittest).

## Alignment (ARKit world -> robot frame)

The alignment is **recorded, not re-estimated**: `docs/m16-01-results/
result.json` stores `frame.origin_world_m` (axle-centre midpoint in
Capture A's ARKit world) and `frame.axes_world` (the robot axes
+X front / +Y axle-left / +Z up expressed in ARKit world). It was
derived in M14-01 from reconstruction primitives (tire centres, axle
axis, plate plane) fitted on the metricized COLMAP cloud, which lives
in the ARKit world (M11), and sign-adjusted in M16-01 so +Z points
along world up (tilt vs gravity 7.0 degrees — the capture table was
tilted, this is a property of the capture, not an error term).

Residual: the transform itself is exact (M16-01 round-trip error
< 1e-5 mm), but its physical accuracy inherits the Capture A
reconstruction errors measured in M12-02 (plate length -7.2 mm /
-3.5 %, plate-top height and hub diameter within about 1-3 mm), so a
several-mm residual against the real robot must be assumed. As an
image-space indicator, this cycle's mask centroid offsets are
1.3-6.0 px horizontally and -4.7 to -0.9 px vertically on the
256x192 grid (1 px ≈ 1.9 mm at the robot's depth); these offsets are
an upper bound that also absorbs mask asymmetry from equipment the
base model does not contain.

## Selected views (pose geometry only)

Candidates: tracking normal, distance 0.20-0.70 m, elevation
5-70 deg, look angle to the robot origin <= 25 deg → 258 of 420
frames. Greedy farthest-azimuth selection picked:

| Frame | Sector | Azimuth | Elevation | Distance |
| ---: | --- | ---: | ---: | ---: |
| 120 | front-right | -60 deg | 30 deg | 0.35 m |
| 65 | rear-left | +119 deg | 42 deg | 0.36 m |
| 93 | rear-right | -151 deg | 43 deg | 0.34 m |

Pairwise azimuth separations are 88-179 degrees: three clearly
different directions.

## Photo silhouette method

Depth-assisted masking on the depth grid (256x192, the comparison
grid): pixels of the smoothed depth map with confidence >= 1 are
unprojected (repo convention, scaled intrinsics), moved through the
recorded camera pose and alignment into the robot frame, and counted
as robot when the 3D point falls inside the model bounding box
dilated by 20 mm. The mask depends on the model only through its
bounding box. Known inclusions: support/floor points inside the
dilated box. Known bias: dark tire surfaces return sparse LiDAR
depth, so tire areas are under-represented in the photo mask.

## Results (first cycle, current base model)

| Frame | IoU | Photo px | Render px | Centroid offset (px) | BBox ratio (w, h) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 120 | 0.687 | 4,894 | 4,880 | (+1.3, -4.7) | (1.04, 0.85) |
| 65 | 0.725 | 4,021 | 5,278 | (+4.9, -2.4) | (0.83, 0.91) |
| 93 | 0.659 | 4,281 | 5,768 | (+6.0, -0.9) | (1.04, 0.80) |

Per-part coverage (fraction of the rendered part confirmed by the
photo silhouette):

| Part | #120 | #65 | #93 |
| --- | ---: | ---: | ---: |
| BasePlate | 0.79 | 0.80 | 0.80 |
| Tire_Left | 0.88 | 0.83 | **0.24** |
| Tire_Right | 0.93 | **0.41** | 0.50 |
| Axle | 1.00 | 0.92 | 0.82 |

## Defect list (recorded only; no model changes in this issue)

1. **Far-side tire not confirmed in rear views** (largest single
   defect): in #93 the rendered Tire_Left has coverage 0.24 with a
   430 px model-excess cell (middle-left); in #65 Tire_Right coverage
   is 0.41. From the rear, the far tire's image area is occupied in
   the photo by the plate and plate-top equipment, and the depth mask
   there does not confirm the rendered tire. Occlusion explains part
   of this; a tire placement/width error is not excluded.
2. **Plate model-excess bands in rear views**: rendered plate cells
   with no photo-silhouette counterpart reach 383 / 304 / 300 /
   296 px (#65 middle-left and lower-left, #93 middle-centre and
   upper-left); plate coverage is 0.79-0.80 in all views. The plate
   outline's end sections are [estimated] values (about 110 mm wide)
   and are the prime suspect, ahead of depth dropout on the plate
   edges.
3. **Photo silhouette where the base model renders nothing**
   (#120 middle-centre 319 px and middle-left 278 px, model-missing):
   the plate-top equipment (control board, battery box, connector)
   is present in the photos/depth but absent from the base model by
   design. Future cycles should also run against
   `build_robot_top.py`, which models that equipment.
4. **Photo bbox height is 0.80-0.91 of the render** in all views
   while widths are 0.83-1.04: the photo silhouette is systematically
   shorter than the render. Consistent with a small plate-top-height
   / tire-diameter scale residual in the Capture A alignment (see
   Residual above) plus depth dropout at the silhouette top edge;
   not resolvable from silhouettes alone.

## Re-running the cycle

On DGX (Blender wrapper `~/rr185-run/run-blender.sh`; a Python venv
with numpy + Pillow at `~/m17compare/venv`, overridable via
`M17COMPARE_PY` / `M17COMPARE_BLENDER`):

```bash
bash scripts/m17_compare/run_cycle.sh \
    <Capture A .rrcapture package> <repo-root> ~/m17compare/cycle
```

Zero human steps after launch; wall time 1.5 s on DGX Spark for the
3-view cycle. Three consecutive runs produced identical IoU values.
The run for this document used a subset package containing
`frames.jsonl` plus the three selected frames' files (all 9 files
verified against the SHA-256 recorded in `frames.jsonl`); selection
and comparison need nothing else.

## Artefacts

Renders, masks, overlays, `selection.json`, `bbox.json` and
`comparison.json` stay on DGX under `~/m17compare/cycle/`
(no binaries in Git). SHA-256 of the key artefacts:

- `comparison.json`: `b80ad701fcb0f56d5adba2080af7ad02a996e360a8d746829d1dfff595d2a669`
- `selection.json`: `4b1a27524e27f549e061ca1b5a98e020a6f01cc4bad2ecde036b7848aa81df5b`
- `bbox.json`: `4a75fdf4a225ade96f216a4cfbdaee55e703fd4940cb39b36f102b41755eb6f9`
- overlays: #120 `707f292332a7de5620f7b97d5effa83397d47d9d192bc38bbd2aa16c5004df56`,
  #65 `af6ed3df3b65f76b974834022b1a8e19c57d47ddc929f30db45622f68b659cae`,
  #93 `6a59a96a3e2958a1b95afc84a5ac54538c7c1e4aa963aa584a369808ecafc55d`
