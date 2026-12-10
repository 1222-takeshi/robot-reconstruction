# M17-05 Plate-top parts and mount design — results (Issue #188)

## Purpose

Expand the maintained robot base model (Issue #187) to the plate-top
equipment recorded in the photographs, and produce one example add-on
mount designed against the model. Design stage only: nothing is
printed, and no new physical measurement is requested. Every equipment
dimension that is not in the measurement record is tagged
`[estimated]` and listed in the verify-before-printing list at the
end.

## Correction (2026-12-10, Issue #210)

The M17-05 placement of the control board and the connector block
was front/rear flipped: they were modelled on the rear plate
section, but Capture A frames 65 / 93 / 120 show both parts on the
front (long) section, on the opposite side of the battery box from
the slotted rear tabs. Both parts have been moved in
`build_robot_top.py` (the board's long axis also follows the
photographs: along X, not Y), the obstacle bounds in
`build_mount_example.py` updated to match, and the equipment
bounds, mount clearance rows and full-model artefact hashes below
are the corrected values. The top and mount scripts were re-run
on 2026-12-10 (all FIT checks pass; the base gate was re-run and
still passes). Full adjudication record:
docs/m17-11-results/README.md. All values remain [estimated].

## Deliverables

- `scripts/m17_model/build_robot_top.py` — the base model plus the
  plate-top / under-plate equipment as separate named objects.
  Structure: the base script is loaded as a library (its trailing
  entry-point call is removed at load time), so its builders and
  parameter table are reused byte-for-byte and the base file itself
  is not modified — its scorer gate is unaffected (verified below).
  A separate file, rather than editing the base script in place,
  keeps the gated A2 deliverable frozen.
- `scripts/m17_model/build_mount_example.py` — the fitted mount
  example, standalone, with its own parameter table.
- Artefacts (STL / OBJ / renders) are generated on DGX in
  `~/m17mount/`; binaries stay out of git.

## Equipment modelled (all [estimated])

Positions are anchored to the plate top plane (+13.2 mm above the
axle centre, [measured]), the axle line, and the plate outline —
whose own provenance is mixed (measured length and narrow width;
[estimated] end sections and corner geometry, as tagged in the
base model); the under-plate items additionally use the
[provisional] plate bottom plane and the [derived] floor plane,
flagged below. Sizes and positions are estimated from the frozen
photographs (IMG_2382 / IMG_2384, M16-02 record: Pico board,
orange connector, battery box strapped across the axle line).
Bounds below are measured back from the built geometry (mm).

| Object | Bounds X | Bounds Y | Bounds Z | Basis |
| --- | --- | --- | --- | --- |
| BatteryBox | −28.0 … 28.0 | −46.5 … 46.5 | 13.2 … 39.7 | box + tape strap shell, across the axle line |
| ControlBoard | 60.5 … 111.5 | −18.5 … 2.5 | 13.2 … 18.3 | Pico-class board (51 × 21 slab + component block), front section, clear of the battery box in X (placement corrected 2026-12-10, Issue #210) |
| ConnectorBlock | 38.0 … 52.0 | 26.0 … 38.0 | 13.2 … 22.2 | orange connector block by the board, front section (placement corrected 2026-12-10, Issue #210) |
| Motor_Left | −16.0 … 16.0 | 27.0 … 49.0 | −14.0 … 10.2 | gearbox envelope under the plate, inboard of the tire |
| Motor_Right | −16.0 … 16.0 | −49.0 … −27.0 | −14.0 … 10.2 | mirror of Motor_Left |
| Caster | 85.0 … 105.0 | −10.0 … 10.0 | −33.6 … 10.2 | bracket + ball (unioned; bracket embeds into the ball as its housing) under the front plate section |

Bounds in this document are values extracted back from the built
model geometry, not physical measurements of the real robot.

Multi-part items (battery box + strap, board slab + components,
caster bracket + ball) are boolean-unioned into single solids, so
the exported meshes contain no internal overlap volumes. The
motor/gearbox blocks are envelopes: the axle passes through them
(the shaft enters the gearbox on the real robot). The top script
runs a pairwise AABB interference screen over every pair involving
an equipment object; the only overlaps are the two intentional
axle–motor penetrations (AABB overlap 641.5 mm³ each, whitelisted
in the script with that reason). Base-internal pairs are covered
by the repo scorer's BVH check in the base gate.

Interfaces that inherit earlier tags: the motor tops and the caster
bracket top sit on the plate bottom plane (+10.2 mm), which depends
on the plate thickness — `[provisional]` (3.0 mm placeholder) in the
base model. The caster ball bottom rests on the floor plane
(−33.6 mm), `[derived]` from the measured tire diameter.

Fit checks from the top script (all pass): BatteryBox, ControlBoard
and ConnectorBlock bottoms sit on the plate top plane (13.2 mm,
within the script's 1e-6 mm tolerance) and their footprints are
inside the plate outline under a full containment test (corners
inside, no polygon vertex inside the footprint rectangle, no
boundary crossings — corner tests alone would not suffice across
the tire cutout step); motor tops are on the plate bottom plane,
their mounting faces pass the same containment test, with 2.3 mm
clearance to the tire inner faces (a model-internal value: the
51.3 mm tire inner face is [derived] from measured values, the
motor bounds are [estimated]); the caster ball bottom is on the
floor plane and its bracket footprint passes containment.

## Mount example — raised sensor mounting plate

Two foot-and-post assemblies stand on the plate top in the front
plate section (feet centred at x = 66, y = ±30) and carry a
horizontal frame (underside z = 58.2, top z = 62.2) with a
16 × 28 mm central window as the sensor aperture. Feet, posts and
frame rails are boolean-unioned into a single solid
(`SensorMount`): the exported STL is one watertight shell — the
script asserts 0 non-manifold edges on every run (volume
22,928 mm³). All mount dimensions are design choices of this
example (`[design]`), not measurements.

Fit, measured back from the built geometry (model values, not
physical measurements). Clearances are 2D gaps between the
axis-aligned XY bounding rectangles of the whole mount (frame
included) and of each obstacle, whose bounds are the full
[estimated] equipment bounds from the top script (battery box
including its strap):

| Check | Result |
| --- | --- |
| Feet bottom on the plate top plane | 13.2 mm (pass, within 1e-6 mm tolerance) |
| Seating patches extracted from the finished mesh | 2 patches of connected downward bottom faces, bounds matching the design footprints, contact area 320.0 mm² each (the full design footprint), each inside the plate outline (full containment test, as for the equipment); the unioned solid is a single connected component |
| Feet max \|y\| | 38.0 mm — inside even the measured narrow plate width (±49.65 mm), so the footprint does not depend on the [estimated] wider front section |
| Frame max \|y\| | 45.0 mm (airborne overhang, no plate interface) |
| Clearance to BatteryBox [estimated] | 18.0 mm (frame rear edge; the feet themselves are 28.0 mm ahead of the box in X) |
| Clearance to ControlBoard [estimated] | 0.0 mm in plan view — corrected 2026-12-10 (Issue #210): the board sits on the front section, under the mount frame; the frame underside (58.2) clears the board top (18.3) by 39.9 mm vertically, and the nearest foot pad clears the board edge by 3.5 mm laterally (the post above it by 6.5 mm). (Originally recorded as 83.5 mm, against the flipped rear placement.) |
| Clearance to ConnectorBlock [estimated] | 0.0 mm in plan view — corrected 2026-12-10 (Issue #210): the connector sits on the front section, partly under the mount frame; the frame underside clears the connector top (22.2) by 36.0 mm vertically, and the nearest foot clears the block by 4.0 mm in X. (Originally recorded as 87.0 mm, against the flipped rear placement.) |

Screw holes: **none in the feet, by design.** The only screw
pattern on the plate in the record is the front 2x2 screw heads,
whose pitch (about 28 × 20 mm) is `[estimated]` and marked "needs
measurement" in M16-02. Under the project rule (mating dimensions
are fixed only from measured values) this example assumes bonding
or clamping; holes may be added only after that pitch is measured.

Mount extracted bounds (mm): SensorMount X 46.0 … 86.0,
Y −45.0 … 45.0, Z 13.2 … 62.2 (single unioned solid; the two foot
pads occupy X 56.0 … 76.0, Y ±(22.0 … 38.0) at the base).

## Verification

All runs on DGX with the Blender 4.0.2 wrapper
(`~/rr185-run/run-blender.sh`), 2026-12-08.

| Check | Result |
| --- | --- |
| Base model gate (repo scorer `scripts/m17_scorer/score_run.py` on the unmodified base script): rerun clean, perturbation regeneration, critical dimensions, valid geometry, parts present, no interpenetration, axle coaxial, OBJ export | **PASS** (all sub-checks) |
| `build_robot_top.py` headless run | exit 0; OBJ has the 10 expected `o` records; all FIT checks pass (above); interference screen shows only the two whitelisted axle–motor penetrations |
| `build_mount_example.py` headless run | exit 0; OBJ has the single `SensorMount` `o` record; 0 non-manifold edges (watertight); all FIT checks pass (above) |

Renders: full model `view_iso.png` / `view_top.png` /
`view_side.png` (corrected generation in `~/m17-210/full/`;
the `~/m17mount/full/` set predates the Issue #210 correction); mount `view_iso.png` /
`view_top.png` (in `~/m17mount/mount/`). The iso and top renders of
the full model were inspected: the battery box crosses the axle
line with its strap, the board and orange connector sit on the front
section (placement corrected 2026-12-10, Issue #210), the caster ball touches the floor line under the front
section — consistent with the M16-02 photo notes.

## Model artefacts (DGX, binaries stay out of git)

| File | Location (DGX) | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| full/model_top.stl | `~/m17-210/full/` | 307,784 | `d1a893c6a8889bdcd76f3e3c0c7255658b4a7db0643d13127268167acb1fb12a` |
| full/model_top.obj | `~/m17-210/full/` | 239,928 | `9c2dff4c45d7b53f57cfcf13e614577824abfa411953d5e373d4970d17bbd918` |
| full/model_top.mtl | `~/m17-210/full/` | 2,089 | `b6e86c988b7fdee382e2c02b7b8130ee5025a94414a0b1c1dc75bfbd15dfdf46` |
| full/view_iso.png | `~/m17-210/full/` | 219,856 | `ded84904caf9ff3956933ebfb04f0bae894300e81b78b2b92cda42c3c81a58a0` |
| full/view_top.png | `~/m17-210/full/` | 215,935 | `d1b9c40493fedbfc195767971d00e45fc88ffbb68d81abfadba18f9e39a54743` |
| full/view_side.png | `~/m17-210/full/` | 176,554 | `cda0ad9b57b8340b70801df065f53f6eab660e64213b3cf9c7229ffe089e18b9` |
| mount/mount.stl | `~/m17mount/mount/` | 9,284 | `2ab94a37f296456f1513e6c87cacd644582ce1cbcc3747424caa0f119e8e0be9` |
| mount/mount.obj | `~/m17mount/mount/` | 4,981 | `46ac0d4d5a35731d039118fc8ae17d197f49477aa75bf8a7341b97e22ef63658` |
| mount/mount.mtl | `~/m17mount/mount/` | 236 | `a208b327569409ba408c82ab5b6d91336dcc26763208aac5b688da8d4ce7fc1d` |
| mount/view_iso.png | `~/m17mount/mount/` | 206,213 | `fc01cc5b67255c2e8e399aeadb03303f58be89ef01e860c1120214f0baef316a` |
| mount/view_top.png | `~/m17mount/mount/` | 190,944 | `fd2c48ad9fe532641f06c7bb4daa921e105bbc00a49bd7519fc9adb3265fa0d2` |

(Geometry exports are byte-identical across regenerations; PNG
renders are not byte-stable between runs, so the PNG sizes and
hashes above are those of the generation in the Location
column. The full-model rows are the corrected generation of
2026-12-10 under Issue #210; the pre-correction generation of
2026-12-08 remains in `~/m17mount/full/`. The mount solid did
not change: its geometry exports (STL/OBJ/MTL) regenerated
byte-identically in `~/m17-210/mount/`; the mount PNG rows
above are the 2026-12-08 generation in `~/m17mount/mount/`.)

## Verify before printing — [estimated] interface dimensions

Nothing in this issue is print-ready. Before any part is printed
or fitted against the real robot, verify each of these against
the physical robot:

1. **Front 2x2 screw-head pitch, about 28 × 20 mm [estimated]** —
   the mount feet carry no holes; measure the pitch before adding
   holes or switching from bonding/clamping to screwed fixing.
2. **Plate thickness, 3.0 mm [provisional]** — sets the plate
   bottom plane (+10.2 mm) used by the motor tops and the caster
   bracket top.
3. **Battery box size and position [estimated]** — the mount's
   18.0 mm clearance is measured against this estimated obstacle;
   the real box (and its strap and wiring) may sit differently.
4. **Control board and connector block size and position
   [estimated]** — clearances to the mount are indicative only.
   (Section placement corrected 2026-12-10 under Issue #210:
   both parts sit on the front section, and the mount frame
   passes over them — the corrected margins are the small values
   in the mount fit table above, not the 83.5 / 87.0 mm first
   recorded.)
5. **Motor/gearbox block size and position [estimated]** — the
   2.3 mm tire clearance is internal to the model.
6. **Caster position, ball size, bracket footprint, installed
   height and attachment [estimated]** — floor contact is derived
   from the tire radius, not from a caster measurement; how the
   real caster bracket seats against the plate underside is not
   in the record.
7. **Plate front/rear section width, about 110 mm [estimated]** —
   the mount feet were deliberately kept inside the measured
   narrow width, but any wider future fitting must not rely on
   the estimated outline.
8. **Equipment heights [estimated]** — battery box top (39.7 mm)
   and connector top (22.2 mm) bound the space under any future
   cover or upper deck; they are photo estimates.
9. **Foot seating patches and fixing method (unverified)** — the
   measured plate-top height fixes the seating plane, but the
   record does not establish that the two foot patches
   (X 56 … 76, Y ±(22 … 38)) are flat and unobstructed: check for
   raised screw heads, wiring and surface steps at those patches.
   If clamping is chosen instead of bonding, also check clamp jaw
   access, the local plate edge shape, and the plate thickness
   (item 2) at the clamp positions. Any fastening interface must
   be defined from those checks, not from this model.

Physical fit verification (an actual print and a fitting session)
is out of scope here and awaits a future print/measurement
session.

## Reproduction

```bash
# base gate (from the repository root, on the DGX Blender environment)
mkdir -p /tmp/run188 && cp scripts/m17_model/build_robot_base.py /tmp/run188/build_model.py
python3 scripts/m17_scorer/score_run.py /tmp/run188 /tmp/run188/gate.json

# full model with equipment
~/rr185-run/run-blender.sh --background --python-exit-code 1 \
    --python scripts/m17_model/build_robot_top.py -- --out-dir ~/m17mount/full

# mount example
~/rr185-run/run-blender.sh --background --python-exit-code 1 \
    --python scripts/m17_model/build_mount_example.py -- --out-dir ~/m17mount/mount
```
