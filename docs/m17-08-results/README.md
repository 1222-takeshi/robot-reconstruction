# M17-08 Render-vs-photo comparison loop — results

## What was built

`scripts/m17_compare/` — a fully automated cycle that renders the
current model (`scripts/m17_model/build_robot_base.py`) from real
ARKit camera poses of Capture A and compares the silhouettes:

| File | Role |
| --- | --- |
| `alignment.py` | ARKit world <-> robot frame transforms (recorded M16-01 alignment, validated as a right-handed orthonormal basis), depth unprojection (repo convention) |
| `list_frames.py` | Lists every Capture A frame with its pose in the robot frame; deterministically selects views by pose geometry |
| `render_views.py` | Blender: builds the current model, renders the whole-robot silhouette and a visible-part ID pass from the selected poses |
| `photo_mask.py` | Photo silhouette and valid-depth mask from ARKit depth (method below) |
| `compare.py` | IoU (raw and judged-only), per-part visible coverage, defect list, overlay images |
| `compare_logic.py` | Pure-stdlib logic shared by the tools and the tests |
| `run_cycle.sh` | One-command driver: select -> render -> mask -> compare |

Tests: `tests/test_m17_compare.py` (11 tests, stdlib unittest,
including a transpose-sensitive camera-pose test).

## Alignment (ARKit world -> robot frame)

The alignment is **recorded, not re-estimated**: `docs/m16-01-results/
result.json` stores `frame.origin_world_m` (axle-centre midpoint in
Capture A's ARKit world) and `frame.axes_world` (the robot axes
+X front / +Y axle-left / +Z up expressed in ARKit world). It was
derived in M14-01 from reconstruction primitives (tire centres, axle
axis, plate plane) fitted on the metricized COLMAP cloud, which lives
in the ARKit world (M11), and sign-adjusted in M16-01 so +Z points
along world up (tilt vs gravity 7.0 degrees — the capture table was
tilted; a property of the capture, not an error term).

Residual: the transform itself is exact (M16-01 round-trip error
< 1e-5 mm), but its physical accuracy inherits the Capture A
reconstruction errors measured in M12-02 (plate length -7.2 mm /
-3.5 %, plate-top height and hub diameter within about 1-3 mm), so a
several-mm residual against the real robot must be assumed. This
cycle's mask centroid offsets (1.3-6.0 px horizontally, -4.7 to
-0.9 px vertically on the 256x192 grid) are reported as image-space
diagnostics only: mask asymmetry can cancel a pose-induced offset as
well as amplify it, and the mm-per-pixel scale varies with scene
depth, so they do **not** bound the registration error.

## Selected views (pose geometry only)

Candidates: tracking normal, distance 0.20-0.70 m, elevation
5-70 deg, look angle to the robot origin <= 25 deg → 258 of 420
frames. Greedy farthest-azimuth selection picked:

| Frame | Sector | Azimuth | Elevation | Distance |
| ---: | --- | ---: | ---: | ---: |
| 120 | front-right | -60 deg | 30 deg | 0.35 m |
| 65 | rear-left | +119 deg | 42 deg | 0.36 m |
| 93 | rear-right | -151 deg | 43 deg | 0.34 m |

Achieved minimum pairwise azimuth separation: 90.4 degrees
(recorded in `selection.json`).

## Photo silhouette method

Depth-assisted masking on the depth grid (256x192, the comparison
grid): pixels of the smoothed depth map with confidence >= 1 are
unprojected (repo convention, scaled intrinsics), moved through the
recorded camera pose and alignment into the robot frame, and counted
as robot when the 3D point falls inside the model bounding box
dilated by 20 mm. The mask depends on the model only through its
bounding box. The valid-depth mask (pixels with usable depth at all)
is saved alongside, because a rendered pixel where the photo has no
valid depth cannot be judged: such pixels are reported separately
(`render_unknown_depth_px`, blue in the overlays) and excluded from
the judged IoU and from defect ranking. Known inclusions: support /
floor points inside the dilated box. Known bias: dark tire surfaces
return sparse LiDAR depth.

Per-part numbers come from a visible-part ID pass (all parts
rendered together, each in a flat ID colour), so a part is only ever
measured where it is actually visible in the full scene. Coverage is
a silhouette-overlap measure; it does not establish part identity in
the photo.

## Results (first cycle, current base model)

| Frame | IoU | IoU (judged only) | Photo px | Render px | Render px with no valid depth |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 120 | 0.687 | 0.801 | 4,894 | 4,880 | 822 |
| 65 | 0.725 | 0.939 | 4,021 | 5,278 | 1,227 |
| 93 | 0.659 | 0.914 | 4,281 | 5,768 | 1,689 |

Per-part visible coverage (photo-confirmed fraction of the visible
rendered part):

| Part | #120 | #65 | #93 |
| --- | ---: | ---: | ---: |
| BasePlate | 0.79 (3,317 px) | 0.79 (3,879 px) | 0.80 (4,499 px) |
| Tire_Left | 0.71 (323 px) | 0.83 (1,013 px) | 0.00 (464 px) |
| Tire_Right | 0.93 (1,240 px) | 0.00 (386 px) | 0.50 (805 px) |
| Axle | not visible | not visible | not visible |

## Defect list (recorded only; no model changes in this issue)

1. **Photo silhouette where the base model renders nothing**
   (model-missing, unattributed): the largest judged defects —
   #120 middle-centre 319 px, middle-left 278 px, middle-centre
   260 px; #93 middle-centre 238 px. In the photos these areas are
   the plate-top equipment (control board, battery box, connector),
   which the base model does not contain by design. Future cycles
   should also run against `build_robot_top.py`, which models that
   equipment.
2. **Far-side tire is unjudgeable in the rear views**: Tire_Left in
   #93 and Tire_Right in #65 have coverage 0.00, but their image
   areas are dominated by pixels with no valid depth (worst cell:
   415 unknown vs 15 judged model-excess px). This is primarily an
   observability limit of the depth mask (occlusion by the plate and
   equipment, low-confidence returns), **not** an established
   geometry error. The near-side tires are confirmed at 0.71-0.93.
3. **Plate silhouette broadly matches**: coverage 0.79-0.80 in all
   views and judged model-excess is small (<= 44 px per grid cell).
   The remaining non-confirmation concentrates at the silhouette
   edges, consistent with the alignment residual and depth dropout;
   at judged-pixel level there is no support for a plate outline
   error (the larger raw excess counts are unknown-depth artefacts).
4. **Axle is not visible in any selected view** (0 visible px in
   the ID pass): these three views cannot assess the axle. A
   lower-elevation side view would be needed.
5. **Photo bbox height is 0.80-0.91 of the render** in all views
   while widths are 0.83-1.04. Hypotheses (not separable from
   silhouettes alone): a small vertical scale residual in the
   Capture A alignment, plus depth dropout at the silhouette top
   edge.

## Re-running the cycle

On DGX (Blender wrapper `~/rr185-run/run-blender.sh`; a Python venv
with numpy + Pillow at `~/m17compare/venv`, overridable via
`M17COMPARE_PY` / `M17COMPARE_BLENDER`):

```bash
bash scripts/m17_compare/run_cycle.sh \
    <Capture A .rrcapture package> <repo-root> ~/m17compare/cycle
```

Zero human steps after launch; wall time 1.5 s on DGX Spark for the
3-view cycle, and repeated runs produce identical IoU values. The
run for this document used a subset package containing
`frames.jsonl` plus the three selected frames' files (all 9 files
verified against the SHA-256 recorded in `frames.jsonl`); selection
and comparison need nothing else. Overlay legend: yellow = overlap,
green = photo only, red = render only (judged), blue = render where
the photo has no valid depth.

## Artefacts

Renders, masks, overlays, `selection.json`, `bbox.json` and
`comparison.json` stay on DGX under `~/m17compare/cycle/`
(no binaries in Git). SHA-256 of the key artefacts:

- `comparison.json`: `3b1b96397f8b3e49c36bb39ef71e735fec8547992da1964cfb1f9e25e500e462`
- `selection.json`: `93c8c943bf5409c2b9a258319b882e463f6a860d14b9793e6500b519cc648111`
- `bbox.json`: `4a75fdf4a225ade96f216a4cfbdaee55e703fd4940cb39b36f102b41755eb6f9`
- overlays: #120 `680b84d9b2492e847e3cf29539f46ad4800264600c36f56549a993652b658315`,
  #65 `6462742b8b6a7036485ed6d06e662e859d48fbc3c4a200349e51e4f0bc8fa855`,
  #93 `1ce5bed1859bbb980fdb4b21f4e740fab814cedc45751315766e15549b7b43ab`
