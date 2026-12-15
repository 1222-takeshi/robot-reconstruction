# Fit-check session guide

One sitting: print and fit the sensor mount (Part A), measure the robot (Part B), send the results back (Part C). All dimensions in mm.

A script that runs this session and records the answers is described in [fitcheck-tool.md](fitcheck-tool.md).

## Preparation

- The printed mount (see [print-settings.md](print-settings.md))
- Calipers
- 300 mm steel ruler
- A straightedge (the ruler edge is acceptable)
- Smartphone or camera
- This guide, with its fill-in table
- A pen

## Reference frame

- Origin: midpoint of the axle centre line.
- +X: front (the caster side). +Y: robot's left, seen from behind looking forward. +Z: up.
- Plate top plane: 13.2 above the axle centre (measured).
- Plate: length 206.3 (measured), front end at X +128.15, rear end at X -78.15. Width 99.3 (measured) at the tire cutouts, about 110 (estimated) at the front and rear sections.
- Floor plane: -33.6 (derived from the measured tire diameter, 67.2).
- **Plate centre line:** the lengthwise (front-to-rear) line midway between the left and right edges, crossing the axle line at its midpoint.

## Part A: print and fit

### A1. Print

1. Print the mount following [print-settings.md](print-settings.md), including the pre-print checklist.
2. Do the post-print checks.

### A2. Seat the mount

Place the mount on the plate top, feet down, in the front plate section:

- Foot centres **62.15 behind the plate's front edge**.
- One foot centre **30 to each side** of the plate centre line.
- The footprints span **52.15 to 72.15** behind the front edge. Each foot covers 22 to 38 from the centre line.

Do not bond it. Check:

- [ ] Both feet sit flat, with no rocking.
- [ ] No contact with the battery box. The model clearance is 18.0 against an estimated box. Real gap, roughly, by ruler: ______
- [ ] The frame window is unobstructed from above.
- [ ] Nothing presses on wiring.

### A3. Photos

1. Top view of the whole plate with the mount seated.
2. Front-quarter view showing both feet and the battery box gap.
3. Side view showing the frame height over the plate.
4. Close-up of each foot patch contact.
5. Any place where the mount touches or nearly touches something it should not.

Then remove the mount.

## Part B: measure

Work in the order below to handle the robot as little as possible: plate, then plate-top equipment, then under-plate items. Write each value in the fill-in table as you take it. The `#` in the headings is the verify-item number.

### Conversions

- **Position along X:** measure from the plate front edge to the item's centre (or to its near and far faces, and average the two). Model centre X = 128.15 - (distance from front edge). Items behind the axle line give negative values. Write down the raw distance too.
- **Position along Y:** measure the offset from the plate centre line to the item's centre. Left is +Y, right is -Y. Record the side in the Notes column.

### B1. Plate (robot upright)

**#1 Front screw-head pitch** (calipers; model note about 28 x 20, estimated)
The pitch is the centre-to-centre distance of the 2 x 2 screw heads, in X (front-rear) and in Y (left-right).
Method: measure one screw head diameter, d. For two heads in a row, measure across their outer edges, W. Pitch = W - d. Do this once front-to-rear (X) and once left-to-right (Y).

**#7 Front and rear section width** (ruler; use calipers if they span it)
Measure edge to edge, perpendicular to the centre line, once in the front section and once in the rear section.

**#2 Plate thickness** (calipers)
Clamp the jaws across a bare part of the plate edge, clear of screws, tape and wiring.

**#9 Foot seating patches** (visual and tactile inspection, plus photos)
This item cannot be measured with calipers or a ruler. Inspect the two patches, 52.15 to 72.15 behind the front edge and 22 to 38 to each side of the centre line.

| Question | Left foot | Right foot | Photo ref |
|---|---|---|---|
| Is the patch flat? | yes / no | yes / no | |
| Is it free of obstructions (raised screw heads, wiring, surface steps)? | yes / no | yes / no | |
| If clamping: can the clamp jaws get access? | yes / no | yes / no | |
| If clamping: is the local plate edge shape suitable for a clamp? | yes / no | yes / no | |

Plate edge shape at the clamp positions (describe): ______________________

Plate thickness at the clamp positions (calipers): left ______ right ______

Fixing decision (record one):

- Chosen fixing method: bonding / clamping / screwed (circle one). Screwed fixing is possible only if the pitch from item 1 was measured; the feet have no holes yet, so screwed fixing also needs a later design change.
- Is the chosen method feasible at these patches? yes / no
- If no, what blocks it: ______________________

### B2. Plate-top equipment

**#3 Battery box** (size: calipers, or ruler if too wide; position: ruler)
- Size along X (front-rear) and along Y (left-right), outer faces of the box, excluding the strap.
- Centre position along X: distances from the plate front edge to the box's front and rear faces, averaged. Offset from the axle line = 128.15 - (that average). The model assumes 0.
- Also note any Y offset from the centre line, and any wiring that sticks out toward the mount.

**#8 Battery box height** (calipers depth rod, or ruler)
From the plate top to the top of the box itself. The model box height is 26.0 (top at 39.2 in robot Z). The strap sits a further 0.5 proud, giving the model's highest point of 39.7. Note the strap height separately if it differs visibly.

**#4 Control board** (calipers; position: ruler)
- The board sits on the front (long) plate section, beyond the battery box from the axle line (placement corrected 2026-12-10, Issue #210).
- Size along X and along Y, outer board edges.
- Board thickness: the bare board only, at an edge.
- Component height: from the board's top face to the top of the tallest component.
- Centre position in X and Y (see Conversions).

**#4 Connector block** (orange, by the board; calipers; position: ruler)
- Size along X and along Y.
- Centre position in X and Y (see Conversions).

**#8 Connector block height** (calipers depth rod, or ruler)
From the plate top to the top of the block (model 9.0, top at 22.2 in robot Z).

### B3. Under the plate

Take the heights from the floor first, with the robot standing on its tires and caster on a flat table. Then lift or tilt the robot for the sizes and positions.

**#5 Motor block bottom** (ruler, robot standing)
Measure the height of the block's bottom face above the surface, h_floor.
`MOTOR_BOTTOM_MM = h_floor - 33.6`

**#6 Caster heights** (ruler, robot standing)
- Installed height: from the plate underside down to the floor contact. The model expects the bracket top at the plate bottom (+10.2) and the ball bottom at -33.6, a height of 43.8. Note any spacer or gap between the bracket and the plate.
- Bracket bottom: height of the bracket's bottom face above the surface, h_bracket. `CASTER_BRACKET_BOTTOM_MM = h_bracket - 33.6`

**#5 Motor/gearbox blocks** (calipers; position: ruler; robot tilted)
- Size along X and along Y of the motor and gearbox envelope.
- Distance from the plate centre line to each block's centre. Record both sides.
- Offset of each block's centre from the axle line along X: distances from the axle line to the block's front and rear faces, averaged; note the direction (+ = ahead of the axle line). The model assumes 0.

**#6 Caster** (robot tilted)
- Centre position along X, from the plate front edge (ruler).
- Centre offset from the plate centre line along Y (ruler). The model assumes 0.
- Bracket footprint along X and along Y (calipers).
- Ball diameter (calipers). This works only if the jaws reach the ball's equator past the bracket. If they do not, record the exposed height of the ball below the bracket and take a close-up photo with the ruler in frame.
- How it is attached (screws, tape, glue): note it and photograph it.

### Fill-in table

| # | Item | Parameter (script constant) | Current model value (mm) | Measured (mm) | Tool | Notes |
|---|---|---|---|---|---|---|
| 1 | Screw pitch X | new: `FRONT_SCREW_PITCH_X_MM` | about 28 | | Calipers | W = ____ d = ____ |
| 1 | Screw pitch Y | new: `FRONT_SCREW_PITCH_Y_MM` | about 20 | | Calipers | W = ____ d = ____ |
| 7 | Front section width | `PLATE_END_SECTION_WIDTH_MM` (front) | 110.0 | | Ruler | One parameter covers both ends |
| 7 | Rear section width | `PLATE_END_SECTION_WIDTH_MM` (rear) | 110.0 | | Ruler | Note any front/rear difference |
| 2 | Plate thickness | `PLATE_THICKNESS_MM` | 3.0 (provisional) | | Calipers | |
| 3 | Battery box size X | `BATTERY_BOX_X_MM` | 56.0 | | Calipers / ruler | |
| 3 | Battery box size Y | `BATTERY_BOX_Y_MM` | 92.0 | | Calipers / ruler | |
| 8 | Battery box height above plate top | `BATTERY_BOX_H_MM` | 26.0 | | Calipers / ruler | Exclude strap |
| 8 | Strap height above box top | `STRAP_PROUD_MM` | 0.5 | | Calipers / ruler | Highest point = plate top + box height + this |
| 3 | Battery box centre X offset from axle line | none | 0 | | Ruler | Record offset; a centre parameter is added only if the offset is not ~0 |
| 3 | Battery box centre Y offset from centre line | none | 0 | | Ruler | Side: left / right; same centre-parameter rule |
| 4 | Board size X | `BOARD_X_MM` | 51.0 | | Calipers | |
| 4 | Board size Y | `BOARD_Y_MM` | 21.0 | | Calipers | |
| 4 | Board thickness | `BOARD_THICKNESS_MM` | 1.6 | | Calipers | |
| 4 | Board component height | `BOARD_COMPONENT_H_MM` | 3.5 | | Calipers | Above board top face |
| 4 | Board centre X | `BOARD_CENTRE_X_MM` | 86.0 | | Ruler | From front edge: ____ |
| 4 | Board centre Y | `BOARD_CENTRE_Y_MM` | -8.0 | | Ruler | Side: left / right |
| 4 | Connector size X | `CONNECTOR_X_MM` | 14.0 | | Calipers | |
| 4 | Connector size Y | `CONNECTOR_Y_MM` | 12.0 | | Calipers | |
| 8 | Connector height above plate top | `CONNECTOR_H_MM` | 9.0 | | Calipers / ruler | |
| 4 | Connector centre X | `CONNECTOR_CENTRE_X_MM` | 45.0 | | Ruler | From front edge: ____ |
| 4 | Connector centre Y | `CONNECTOR_CENTRE_Y_MM` | 32.0 | | Ruler | Side: left / right |
| 5 | Motor block size X | `MOTOR_X_MM` | 32.0 | | Calipers | |
| 5 | Motor block size Y | `MOTOR_Y_MM` | 22.0 | | Calipers | |
| 5 | Motor centre distance from centre line | `MOTOR_CENTRE_Y_MM` | 38.0 (+/-) | | Ruler | Left: ____ right: ____ |
| 5 | Motor block centre X offset from axle line | none | 0 | | Ruler | + = ahead of the axle line; a centre parameter is added only if the offset is not ~0 |
| 5 | Motor block bottom | `MOTOR_BOTTOM_MM` | -14.0 | | Ruler | h_floor = ____ ; value = h_floor - 33.6 |
| 6 | Caster centre X | `CASTER_CENTRE_X_MM` | 95.0 | | Ruler | From front edge: ____ |
| 6 | Caster centre Y offset from centre line | none | 0 | | Ruler | Side: left / right; same centre-parameter rule |
| 6 | Caster bracket size X | `CASTER_BRACKET_X_MM` | 16.0 | | Calipers | |
| 6 | Caster bracket size Y | `CASTER_BRACKET_Y_MM` | 16.0 | | Calipers | |
| 6 | Caster bracket bottom | `CASTER_BRACKET_BOTTOM_MM` | -16.0 | | Ruler | h_bracket = ____ ; value = h_bracket - 33.6 |
| 6 | Caster installed height (plate underside to floor) | none — check value | 43.8 expected | | Ruler | Compare with 46.8 - measured plate thickness; note any difference |
| 6 | Caster attachment | none | — | | Visual | Screws / tape / glue: ______ ; spacer or gap between bracket and plate: ______ |
| 6 | Caster ball diameter | `CASTER_BALL_R_MM` (radius = diameter / 2) | 20.0 diameter | | Calipers | If jaws cannot reach: exposed height = ____ , photo |

## Part C: what to send back

1. The filled table (a photo of the filled page is acceptable).
2. The Part A photos, plus any taken during Part B.
3. The item 9 answers, including the fixing decision.
4. One line on how the mount felt when seated: rocking, solid, or interfering.

Also include the real battery box gap from A2, and the size readout shown by the slicer (it should read 40.0 x 90.0 x 49.0).

With these returned, the model update is a desk task following [apply-measurements.md](apply-measurements.md). No second session is needed unless the mount itself has to change.
