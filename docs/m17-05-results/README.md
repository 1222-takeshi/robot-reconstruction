# M17-05 Plate-top parts and mount design — results (Issue #188)

## Purpose

Expand the maintained robot base model (Issue #187) to the plate-top
equipment recorded in the photographs, and produce one example add-on
mount designed against the model. Design stage only: nothing is
printed, and no new physical measurement is requested. Every equipment
dimension that is not in the measurement record is tagged
`[estimated]` and listed in the verify-before-printing list at the
end.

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

Positions are anchored to measured references only: the plate
outline, the plate top plane (+13.2 mm above the axle centre,
[measured]) and the axle line. Sizes and positions are estimated
from the frozen photographs (IMG_2382 / IMG_2384, M16-02 record:
Pico board, orange connector, battery box strapped across the axle
line). Bounds below are measured back from the built geometry (mm).

| Object | Bounds X | Bounds Y | Bounds Z | Basis |
| --- | --- | --- | --- | --- |
| BatteryBox | −28.0 … 28.0 | −46.5 … 46.5 | 13.2 … 39.7 | box + tape strap, across the axle line |
| ControlBoard | −70.5 … −19.5 | −25.5 … −4.5 | 13.2 … 18.3 | Pico-class board (51 × 21 slab + component block), rear section |
| ConnectorBlock | −52.0 … −38.0 | 2.0 … 14.0 | 13.2 … 22.2 | orange connector block by the board |
| Motor_Left | −16.0 … 16.0 | 27.0 … 49.0 | −14.0 … 10.2 | gearbox block under the plate, inboard of the tire |
| Motor_Right | −16.0 … 16.0 | −49.0 … −27.0 | −14.0 … 10.2 | mirror of Motor_Left |
| Caster | 85.0 … 105.0 | −10.0 … 10.0 | −33.6 … 10.2 | bracket + ball under the front plate section |

Interfaces that inherit earlier tags: the motor tops and the caster
bracket top sit on the plate bottom plane (+10.2 mm), which depends
on the plate thickness — `[provisional]` (3.0 mm placeholder) in the
base model. The caster ball bottom rests on the floor plane
(−33.6 mm), `[derived]` from the measured tire diameter.

Fit checks from the top script (all pass): BatteryBox, ControlBoard
and ConnectorBlock bottoms are exactly on the plate top plane
(13.2 mm) and their footprints are inside the plate outline; motor
tops are on the plate bottom plane with 2.3 mm clearance to the
tire inner faces; the caster ball bottom is on the floor plane.

## Mount example — raised sensor mounting plate

Two foot-and-post assemblies stand on the plate top in the front
plate section (feet centred at x = 66, y = ±30) and carry a
horizontal frame (z = 58.2 … 62.2) with a 16 × 28 mm central window
as the sensor aperture. All mount dimensions are design choices of
this example (`[design]`), not measurements.

Fit, measured back from the built geometry:

| Check | Result |
| --- | --- |
| Feet bottom on the plate top plane | 13.2 mm exactly (pass) |
| Foot footprint inside the plate outline | pass (all pad corners) |
| Feet max \|y\| | 38.0 mm — inside even the measured narrow plate width (±49.65 mm), so the footprint does not depend on the [estimated] wider front section |
| Frame max \|y\| | 45.0 mm (airborne overhang, no plate interface) |
| Clearance to BatteryBox [estimated] | 18.0 mm (frame rear edge; the feet themselves are 28.0 mm ahead of the box in X) |
| Clearance to ControlBoard [estimated] | 65.5 mm |
| Clearance to ConnectorBlock [estimated] | 84.0 mm |

Screw holes: **none in the feet, by design.** The only screw
pattern on the plate in the record is the front 2x2 screw heads,
whose pitch (about 28 × 20 mm) is `[estimated]` and marked "needs
measurement" in M16-02. Under the project rule (mating dimensions
are fixed only from measured values) this example assumes bonding
or clamping; holes may be added only after that pitch is measured.

Mount extracted bounds (mm): MountFootPost_Left X 56.0 … 76.0,
Y 22.0 … 38.0, Z 13.2 … 58.2; MountFootPost_Right mirrored in Y;
MountTopFrame X 46.0 … 86.0, Y −45.0 … 45.0, Z 58.2 … 62.2.

## Verification

All runs on DGX with the Blender 4.0.2 wrapper
(`~/rr185-run/run-blender.sh`), 2026-12-08.

| Check | Result |
| --- | --- |
| Base model gate (repo scorer `scripts/m17_scorer/score_run.py` on the unmodified base script): rerun clean, perturbation regeneration, critical dimensions, valid geometry, parts present, no interpenetration, axle coaxial, OBJ export | **PASS** (all sub-checks) |
| `build_robot_top.py` headless run | exit 0; OBJ has the 10 expected `o` records; all FIT checks pass (above) |
| `build_mount_example.py` headless run | exit 0; OBJ has the 3 expected `o` records; all FIT checks pass (above) |

Renders: full model `view_iso.png` / `view_top.png` /
`view_side.png` (in `~/m17mount/full/`); mount `view_iso.png` /
`view_top.png` (in `~/m17mount/mount/`). The iso and top renders of
the full model were inspected: the battery box crosses the axle
line with its strap, the board and orange connector sit on the rear
section, the caster ball touches the floor line under the front
section — consistent with the M16-02 photo notes.

## Model artefacts (DGX `~/m17mount/`, binaries stay out of git)

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| full/model_top.stl | 310,884 | `248e8b03371da461c66847765513e630a8f5a5cb71c3fd96451f33cf0ad08348` |
| full/model_top.obj | 245,212 | `490d975af514f063ea12570eb532a4ac8ef205ca5bbbe39decd52d61a56c1081` |
| full/model_top.mtl | 2,089 | `b6e86c988b7fdee382e2c02b7b8130ee5025a94414a0b1c1dc75bfbd15dfdf46` |
| full/view_iso.png | 217,113 | `0ed687f8ba958ded47adf75491e72a8032a34fcdb154d769bb780029693a97b9` |
| full/view_top.png | 220,386 | `95430e5670e314ee43f25276fc17187a86f84fe564a0ff9be4483b977561e00f` |
| full/view_side.png | 176,520 | `364499db2e6ebb101c49b6b22f11f4752ccd0e244e9a192286babfb10246dee6` |
| mount/mount.stl | 4,884 | `133e00f5b9bcb71d1622f0bbdf32469157a89ac70daf1b544d675cdcc94f1853` |
| mount/mount.obj | 3,885 | `8834d0b1ac53cc56b703072b0620c89742a0aea6060f84c391ee651bbf65f52f` |
| mount/mount.mtl | 236 | `a208b327569409ba408c82ab5b6d91336dcc26763208aac5b688da8d4ce7fc1d` |
| mount/view_iso.png | — | `10e3a87ba0beb425f9298d145597eed76f63d6d68b1f33ed592da968309c59d4` |
| mount/view_top.png | — | `fc136627a35065253f98fbefa22f7ee1fde10f87f0fe01b6fdce00d7c7ab3a16` |

(PNG renders are not byte-stable between runs; geometry exports
are. The mount PNG sizes are therefore not recorded.)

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
5. **Motor/gearbox block size and position [estimated]** — the
   2.3 mm tire clearance is internal to the model.
6. **Caster position and ball size [estimated]** — floor contact
   is derived from the tire radius, not from a caster measurement.
7. **Plate front/rear section width, about 110 mm [estimated]** —
   the mount feet were deliberately kept inside the measured
   narrow width, but any wider future fitting must not rely on
   the estimated outline.
8. **Equipment heights [estimated]** — battery box top (39.7 mm)
   and connector top (22.2 mm) bound the space under any future
   cover or upper deck; they are photo estimates.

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
