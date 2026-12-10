# M17-12 Control board section placement — adjudication and correction (Issue #210)

## Question

Issue #188 placed the ControlBoard (Pico-class board) and the
ConnectorBlock on the **rear** plate section
(`BOARD_CENTRE_X_MM = -48.0`, board bounds X −58.5 … −37.5 in
`scripts/m17_model/build_robot_top.py`). During Issue #204, photo
inspection suggested the board actually sits on the **long** plate
section. If the placement were flipped, the sensor-mount clearances
recorded in M17-05 (ControlBoard 83.5 mm, ConnectorBlock 87.0 mm)
and cited by the fit-check package (Issue #202) would have been
computed against the wrong obstacle. This issue adjudicates the
placement from the frozen photographs and corrects the model and
the affected documents if the placement is wrong.

## Verdict

**The M17-05 placement was wrong (front/rear flipped).** The board
and the orange connector sit on the **front (long) plate section**,
on the opposite side of the battery box from the slotted rear tabs.
Both parts have been moved in `build_robot_top.py`; the mount
obstacle bounds, the M17-05 numbers and the fit-check citation
have been corrected (details below). All values remain
`[estimated]`; no dimension was measured or changed in kind, only
the section placement, the board's orientation, and the positions
along X that follow from the photographs.

## Evidence

Frozen Capture A (upright, 420 frames; package
`b4a417d5-b249-44e9-9ae6-8ed232281ff7`), frames inspected at full
1920 × 1440 resolution. Orientation landmarks, unambiguous in all
three frames: the battery box straddles the axle line (it sits
between the two wheels), and the plate section on one side of it
ends in the slotted wooden tabs that Issue #204 established belong
to the **rear** end (the measured end gaps are rear 44.3 mm /
front 94.3 mm, M12-02 E03/E04, so the rear is also the *short*
section). The board section is visibly the long one.

- **Frame 65 (rear-left view).** The slotted rear tabs are on the
  far side of the battery box. On the near side, the long plate
  section carries, in order from the battery box outward: wiring,
  the orange lever connector block, and the green Raspberry Pi
  Pico board (silkscreen readable in a crop), lying flat with its
  long axis along the plate's long direction, in the far half of
  the section, a short margin from the rounded plate end. Silver
  screw heads line the same section.
- **Frame 93 (rear-right view).** Same arrangement from the other
  side: the slotted tab section on one side of the battery box;
  the long section on the other side carries the orange connector
  and the board cluster with screw heads along its edge.
- **Frame 120 (front-right view).** The section facing the camera
  carries the 2 × 2 screw heads — recorded as the **front** screw
  heads in M16-02 — together with the orange connector block and
  the board wiring, on the opposite side of the battery box from
  the short tab section. The screw-head section, the connector
  section and the board section are one and the same: the front.

No frame shows the board or the connector on the tab (rear)
section. The adjudication does not rest on the comparison loop:
cycle 2's per-part coverage is an overlap-only measure against the
whole-robot depth mask (it does not identify which part a photo
pixel belongs to, as its own document states), so it could not
separate the two placements. Direct photo inspection is decisive
here; the re-run below is a consistency check, not the evidence.

Position estimation along X (same photo-proportion method as
M17-05, anchors on the plate axis in frame 65): the Pico's far end
sits a short margin (~16 mm at the board's local scale) inside the
front plate edge (X ≈ +128.2), and the board is 51 mm long, giving
board centre X ≈ +86; the orange connector sits between the
battery box (edge at X = +28) and the board, centre X ≈ +45. The
board's long axis runs along X in the photographs, so the modelled
footprint is rotated with respect to M17-05 (51 along X × 21 along
Y; M17-05 had 21 × 51 with the long axis along Y). Lateral (Y)
estimates are unchanged from M17-05 — the adjudication concerned
the X section, and the photographs do not support a more precise
lateral reading.

## Changes

`scripts/m17_model/build_robot_top.py`:

| Parameter | Before | After |
| --- | --- | --- |
| `BOARD_CENTRE_X_MM` | −48.0 (rear section) | +86.0 (front section) |
| `BOARD_X_MM` / `BOARD_Y_MM` | 21.0 / 51.0 (long axis along Y) | 51.0 / 21.0 (long axis along X) |
| Component block | 15.0 across X, −20 … +15 along Y (`BOARD_COMPONENT_X_MM`, `BOARD_COMPONENT_Y0/Y1_MM`) | −20 … +15 along X, 15.0 across Y (`BOARD_COMPONENT_X0/X1_MM`, `BOARD_COMPONENT_Y_MM`) — same relative span, following the board's long axis |
| `CONNECTOR_CENTRE_X_MM` | −48.0 (rear section) | +45.0 (front section, between battery box and board) |

Extracted bounds after the change (from the rebuilt geometry):
ControlBoard X 60.5 … 111.5, Y −18.5 … 2.5, Z 13.2 … 18.3;
ConnectorBlock X 38.0 … 52.0, Y 26.0 … 38.0, Z 13.2 … 22.2
(both unchanged in size and height; the board's Y bounds change
because the footprint rotated).

`scripts/m17_model/build_mount_example.py`: the `OBSTACLES` bounds
for ControlBoard and ConnectorBlock updated to the corrected
bounds above. The mount solid itself is not modified (its STL/OBJ
regenerate byte-identical to the M17-05 record).

Documents corrected, each visibly marked with a dated correction
note: `docs/m17-05-results/README.md` (equipment bounds, mount
clearance rows, artefact hashes, render description),
`docs/m17-fitcheck/apply-measurements.md` (cited clearance values;
renamed component parameters), and `docs/m17-09-results/README.md`
(correction note over the cycle-2 board/connector reading).

## Mount clearances, recomputed

The mount (feet X 56 … 76 at Y ±(22 … 38); frame X 46 … 86,
Y ±45, underside Z = 58.2) was designed onto the front section
under the flipped assumption that the section was empty. With the
board and connector actually there, the recorded 2D plan-view
AABB clearances become:

| Obstacle | Before (flipped) | After (corrected) |
| --- | ---: | ---: |
| BatteryBox | 18.0 mm | 18.0 mm (unchanged) |
| ControlBoard | 83.5 mm | **0.0 mm in plan view** |
| ConnectorBlock | 87.0 mm | **0.0 mm in plan view** |

A 0.0 plan-view value does **not** mean the mount collides: the
overlap is only with the airborne frame, which passes *over* both
parts. The physical margins are:

- the feet still seat on clear plate (footprint containment and
  the 320.0 mm² seating patches re-verified below): neither foot
  overlaps the board or the connector in plan;
- frame underside (58.2) clears the board top (18.3) by **39.9 mm**
  and the connector top (22.2) by **36.0 mm** vertically;
- the nearest foot pad (Y −38 … −22) clears the board edge
  (Y −18.5) by **3.5 mm** laterally (the post above it, Y −35 … −25,
  clears it by 6.5 mm); the nearest foot clears the connector block
  by **4.0 mm** in X.

So the mount example still fits, but its true margins against the
plate-top equipment are the small values above — not the 83.5 /
87.0 mm recorded under the flipped placement. Anyone reusing the
mount design should work from the corrected numbers.

## Verification

All runs on DGX with the Blender 4.0.2 wrapper, 2026-12-10,
artefacts in `~/m17-210/` (binaries stay out of git):

| Check | Result |
| --- | --- |
| Base model gate (repo scorer on the unmodified base script) | **PASS** (all 8 sub-checks) |
| `build_robot_top.py` headless run | exit 0; all FIT checks pass (board/connector bottoms on the plate top plane, footprints inside the plate outline under the full containment test); interference screen shows only the two whitelisted axle–motor penetrations |
| `build_mount_example.py` headless run | exit 0; both feet seated from the mesh (2 patches of 320.0 mm², inside the plate); clearances as tabulated above; mount STL/OBJ byte-identical to the M17-05 generation |
| Comparison cycle 2 re-run (full variant, corrected model) | see below |

Comparison cycle re-run (`~/m17-210/cycle2-corrected/`,
`comparison.json` SHA-256
`d37b0b2aa751970ea89037d0118d44a0d0c84e491f003464914200626798a844`).
Overall IoU is unchanged to three decimals (frame 120:
0.6756 → 0.6758; 65: 0.7165; 93: 0.6539; judged IoU likewise) —
the two parts are small next to the whole silhouette. The
per-part reading changes exactly where the flip says it should:

| Part | Frame | Coverage, flipped placement | Coverage, corrected |
| --- | ---: | ---: | ---: |
| ControlBoard | 120 (front) | 0.00 (42 visible px) | **1.00 (247 visible px)** |
| ConnectorBlock | 120 (front) | 0.00 (7 visible px) | **1.00 (62 visible px)** |
| ControlBoard | 65 / 93 (rear) | 1.00 / 1.00 (227 / 336 px) | 0.74 / 0.67 (190 / 183 px) |
| ConnectorBlock | 65 / 93 (rear) | 1.00 / 0.91 (82 / 88 px) | 1.00 / 1.00 (61 / 6 px) |

In the front view the flipped board was barely visible behind the
battery box and overlapped no mask pixel; corrected, it renders
prominently and every visible pixel overlaps the photo mask — the
signature the photographs themselves show. In the rear views the
flipped placement's 1.00 coverage was the overlap-only artefact
described above; the corrected far-side placement reads lower,
as expected for a part seen past the battery box on this grid.
This corroborates the photo adjudication; it is not a substitute
for it.

## Corrected artefacts (DGX `~/m17-210/`)

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| full/model_top.stl | 307,784 | `d1a893c6a8889bdcd76f3e3c0c7255658b4a7db0643d13127268167acb1fb12a` |
| full/model_top.obj | 239,928 | `9c2dff4c45d7b53f57cfcf13e614577824abfa411953d5e373d4970d17bbd918` |
| full/model_top.mtl | 2,089 | `b6e86c988b7fdee382e2c02b7b8130ee5025a94414a0b1c1dc75bfbd15dfdf46` (unchanged) |
| mount/mount.stl | 9,284 | `2ab94a37f296456f1513e6c87cacd644582ce1cbcc3747424caa0f119e8e0be9` (unchanged) |
| mount/mount.obj | 4,981 | `46ac0d4d5a35731d039118fc8ae17d197f49477aa75bf8a7341b97e22ef63658` (unchanged) |

(PNG renders were also regenerated; as recorded in M17-05 they are
not byte-stable between runs; the corrected M17-05 table carries
the new sizes and hashes.)

## Execution note

The implementation was done by the coordinating agent directly:
Claude Code on DGX was tried first and was unavailable (its
5-hour usage limit was exhausted, resetting 14:00 JST
2026-12-10), so the work proceeded without it rather than
stalling. Independent review of this change was performed by a
different executor (Codex) before merge.

## Reproduction

```bash
# base gate (from the repository root, on the DGX Blender environment)
mkdir -p /tmp/run210 && cp scripts/m17_model/build_robot_base.py /tmp/run210/build_model.py
python3 scripts/m17_scorer/score_run.py /tmp/run210 /tmp/run210/gate.json

# full model with equipment (corrected placement)
~/rr185-run/run-blender.sh --background --python-exit-code 1 \
    --python scripts/m17_model/build_robot_top.py -- --out-dir ~/m17-210/full

# mount example (recomputed clearances)
~/rr185-run/run-blender.sh --background --python-exit-code 1 \
    --python scripts/m17_model/build_mount_example.py -- --out-dir ~/m17-210/mount

# comparison cycle, full variant, corrected model
bash scripts/m17_compare/run_cycle.sh \
    <Capture A .rrcapture package> <repo-root> ~/m17-210/cycle2-corrected full
```
