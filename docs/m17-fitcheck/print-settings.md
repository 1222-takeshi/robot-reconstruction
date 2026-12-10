# Sensor mount: print settings

Print settings for the sensor mount used in the physical fit-check (Issue #202). All dimensions in mm.

## Part

| Property | Value |
|---|---|
| File | `mount.stl` (binary STL, 9,284 bytes) |
| SHA-256 | `2ab94a37f296456f1513e6c87cacd644582ce1cbcc3747424caa0f119e8e0be9` |
| Generator | `scripts/m17_model/build_mount_example.py` |
| Solid | Single watertight solid `SensorMount`, 0 non-manifold edges |
| Volume | 22,928 mm^3 |
| Size (X x Y x Z) | 40.0 x 90.0 x 49.0 |
| Bounds, robot frame | X 46.0..86.0, Y -45.0..45.0, Z 13.2..62.2 |

Geometry, bottom to top:

- Two foot pads, each 20.0 (X) x 16.0 (Y), 3.0 thick, 320 mm^2 contact area each.
- Two posts, 10 x 10 cross-section.
- A horizontal frame plate, 40.0 (X) x 90.0 (Y), 4.0 thick, underside 45.0 above the foot bottoms, with a central sensor window 16.0 (X) x 28.0 (Y).

The feet have no screw holes, by design. The mount is fixed by bonding or clamping. The foot bottom faces are the bonding interface and must be flat.

**The STL coordinates are in metres.** The part must be scaled x1000 (100000 %) in FlashPrint. After scaling, the size readout must show X 40.0 / Y 90.0 / Z 49.0. Any other readout means the file or the scale is wrong: do not print.

## Printer and build-volume fit

Flashforge Adventurer3, FlashPrint slicer, build volume 150 x 150 x 150.

| Axis | Part | Build volume | Margin |
|---|---|---|---|
| X | 40.0 | 150 | 110.0 |
| Y | 90.0 | 150 | 60.0 |
| Z | 49.0 | 150 | 101.0 |

With a 6 mm brim the footprint becomes 52 x 102, still inside the build volume.

## Orientation

Print as designed, **feet down on the bed**.

- The foot bottom faces become the first layers, giving the flattest possible bonding faces.
- The posts print as vertical walls, strongest in the vertical (load) direction.
- The cost is that the frame underside is an overhang and needs supports.

Do **not** print upside down. The foot pads would print as small overhangs at the top, and their bottom (bonding) faces would be rough.

## Bed adhesion

Only the two foot pads touch the bed: 2 x 320 = 640 mm^2 in total, under a 49.0 tall part. Use a brim. If a brim print fails, fall back to a raft — but a raft leaves the foot bottoms (the bonding faces) less flat, so after a raft print the flatness check in the post-print list is mandatory, and a part whose feet are not flat is reprinted with a brim rather than fitted.

## Material

PLA. This is an indoor fit-check prototype with a low mechanical load (a small sensor) and no heat exposure, and PLA is the standard material for this printer. PETG or ABS is unnecessary at this stage.

## Settings

| Setting | Value |
|---|---|
| Nozzle temperature | 210 degC |
| Bed temperature | 55 degC |
| Layer height | 0.18 (0.12 is an option for finer Z resolution, at longer print time) |
| Shells | 3 |
| Infill | 20 %, grid |
| Print speed | 50 mm/s |
| First layer speed | 20 mm/s |
| Travel speed | 100 mm/s |
| Supports | ON, under the frame underside |
| Brim | ON, about 6 mm |
| Raft | OFF (fallback only) |

In the slice preview, check that the supports rise from the bed to the frame underside across its span, and that no support material intrudes into the sensor window.

## Pre-print checklist (FlashPrint)

1. Select **Adventurer3** as the machine.
2. Load `mount.stl`.
3. **Mandatory:** set scale to **100000 %** on all axes and verify that the size readout is **X 40.0 / Y 90.0 / Z 49.0**.
4. Use **On Platform** so the foot bottoms sit on the build plate (Z = 0).
5. Confirm the orientation is feet-down. Do not auto-rotate.
6. Select the PLA material profile and apply the settings table.
7. Enable supports and brim (or a raft instead of the brim, if the raft fallback is being used).
8. Slice and inspect the preview: the first layer shows both foot pads in full, inside the brim, plus the bases of the supports that rise to the frame; the supports reach the frame underside; the window is open. With a raft, the first layer is the raft itself: check instead the first model layer above the raft (both foot pads in full) and that the supports rise from the raft to the frame underside.
9. Check that the estimated filament use and time are plausible for a 22.9 cm^3 part at 20 % infill.
10. Send to the printer and watch the first layer complete before leaving it.

## Post-print checks

- Let the part cool before removal.
- Remove the brim and supports.
- Check the foot bottoms are flat (rock test on a flat surface, or a straightedge).
- Check the window is clear and measures about 16 x 28.
- Check there is no layer separation on the posts.
