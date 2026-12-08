# M17-06 Modelling handout v2 — base plate, tire and axle

Version 2 (Issue #193). This handout supersedes the version-1 handout
(the dimension table in `docs/m17-01-input-pack/README.md`) for runs
started after rubric v2 registration. It is the complete modelling-facing
input: dimension table, pinned definitions, coordinate frame and export
requirements. Values are measured unless tagged otherwise; provenance
tags follow the pack convention (`measured` / `spec` /
`image-estimated` / `unknown`).

Target parts: base plate x1, tire x2, axle x1, of the small two-wheel
robot. Motor, gearbox and caster geometry are out of scope except as
spatial context.

## Dimension table (all values mm)

| Dimension | Value | Provenance | Note |
| --- | ---: | --- | --- |
| Tire diameter | 67.2 | measured | |
| Tire width | 24.6 | measured | tread width between the tire's two side faces; hub excluded |
| Overall width (outer tire faces) | 151.8 | measured | |
| Plate width (at the tire cutouts) | 99.3 | measured | the plate is wider (about 110 mm, image-estimated) at its front/rear sections; that width is a visual cue only |
| Plate length | 206.3 | measured | |
| Plate end to tire, rear (short side) | 44.3 | measured | plate end to the tangent plane at the tire's outermost point, along the plate long direction |
| Plate end to tire, front (long side) | 94.3 | measured | same definition as rear |
| Hub face spacing | 151.0 | measured | distance between the outer faces of the two yellow hub discs, along the axle |
| Hub diameter | 52.0 | measured | **pinned definition below — read it before modelling the wheel** |
| Plate top above axle centre | 13.2 | measured | **given in v2**; section relation below |
| Tire centre spacing | 127.2 | measured (derived) | consistency value: overall width − tire width. A direct reading of 128.7 also exists in the record (difference −1.5 mm, comparable to the measurement uncertainty); the model must be consistent with the overall-width and tire-width inputs, i.e. with 127.2 |

Closure note: 44.3 + 67.2 + 94.3 = 205.8 against a plate length of
206.3. The 0.5 mm discrepancy is in the measurements themselves; do not
silently absorb it — record how the script distributes it.

## Hub diameter — pinned definition (new in v2)

Source record (M12-02): the measurement request defined item E05 as
"the outer diameter of the yellow hub disc; measure both sides", and
the frozen validation config records the same semantic ("Outer diameter
of the yellow hub disc (mean of two hubs)"). The returned readings were
52 / 52 / 52 mm (steel ruler, 1 mm granularity; the returned set does
not distinguish left and right — a recorded deviation from the request).

So the 52.0 mm is the outer diameter of the **yellow disc** on the
wheel, not any smaller feature at its centre. The record names the
feature but contains no annotated photo, so the following identification
convention is new in v2 (it clarifies the record; it does not change
the measured value):

- The wheel's outer face carries a yellow disc. Its largest circular
  outline — the disc's outer rim — is the hub diameter (52.0 mm).
  If the disc is stepped, the outermost step counts.
- The small raised boss / cap at the very centre of the disc (roughly
  10–19 mm across in the photos, where the axle ends) is **not** the
  hub diameter. In round 1 every arm modelled that boss as "the hub"
  (extracted 10.0–18.5 mm); that identification is wrong under this
  definition.
- The hub face spacing (151.0 mm, above) is measured between the outer
  faces of these same two yellow discs, so the disc's outer face is
  the face at ±75.5 mm from the centre plane in a centred model.

Text annotation of the reference photos (photos are git-external, not
committed; filenames from the M16-02 record, 2026-10-25:
`IMG_2382`, `IMG_2384`): in the side views of the robot, each wheel
shows, from outside in: the black tire (outer diameter 67.2 mm); inside
its rim, a yellow disc whose rim circle is clearly smaller than the
tire but spans most of the wheel's face — that rim circle is the
52.0 mm hub diameter; at the centre of the disc a small boss where the
axle terminates.

```
wheel, seen from outside (axle direction), not to scale

        . - - - - - - - .
     /        tire         \        tire outer diameter 67.2
   |    . - - - - - - .      |
   |   /   yellow disc   \   |      hub diameter 52.0  <-- THIS rim
   |  |      . - .        |  |
   |  |     | boss |      |  |      centre boss ~10-19 (NOT the hub)
   |  |      ' - '        |  |
   |   \               /   |
   |    ' - - - - - - '    |
     \                   /
        ' - - - - - - - '
```

## Plate top above axle centre — section relation (new in v2)

In round 1 this dimension was blind and 8 of 9 runs missed it
(errors +1.3 to +8.8 mm, one at −5.2 mm). Two causes are recorded in
the rubric v2 analysis: the plate thickness is unknown (a free
parameter), so any script that anchors the plate by its bottom face or
its centre inherits its thickness guess in the top-face position; and
no section relation was given. Version 2 therefore gives the relation
explicitly, from the M16-02 plate-height measurement record
(2026-10-25, robot resting on its tires, measured from the plate top
down to the floor):

- floor to plate top: readings 46.9 / 46.6 / 47.0 mm, mean 46.8 mm
- tire radius: 67.2 / 2 = 33.6 mm (the axle centre is one radius above
  the floor)
- plate top above axle centre: 46.8 − 33.6 = 13.2 mm
  (stated uncertainty about ±1 mm, including about 0.5 mm of tire
  deflection under load)

Modelling rule: **anchor the plate by its top face** at
axle centre + 13.2 mm. The plate thickness remains a free parameter
(record the chosen value); whatever thickness is chosen, the top face
stays at +13.2 mm.

```
side section (X-Z plane), not to scale

                 plate top  ----------------------  +13.2 from axle centre
                            [======= plate =======]   thickness: free parameter
   axle centre  - - - - - - - - - - - - - - - - - -  0 (origin height)
                 (tire radius 33.6)
   floor        ----------------------------------  -33.6 from axle centre
                 floor to plate top = 46.8
```

## Unknown and image-estimated items

| Item | Provenance | Rule |
| --- | --- | --- |
| Plate thickness | unknown | Free parameter; record the chosen value; anchor by the top face (above) |
| Plate corner radius; wider front/rear plate sections (about 110 mm) | image-estimated | Visual cue only, never a dimensional constraint |
| Front 2x2 screw-head pitch (about 28 x 20 mm) | image-estimated | Mating dimensions are fixed only from measured values |
| Motor, gearbox, caster geometry | unknown | Out of scope except as spatial context |

## Coordinates, units and export requirements

- External unit: **mm** in tables, reports and extracted values.
- Origin: midpoint of the axle centre line. X: plate long direction,
  the longer plate end (front) is +X. Y: axle direction. Z: up.
- Generation scripts work in metres internally (Blender) and convert
  mm by 0.001; every reported value is converted back to mm.
- **Export requirements (gate items in rubric v2):**
  - OBJ must be in **metres**, in the pack coordinate frame above.
  - OBJ must contain a separate `o` record per part, named
    `BasePlate`, `Tire_Left`, `Tire_Right`, `Axle`. A single merged
    mesh, or group-only (`g`) records, fail the part-completeness gate.
  - **Blender export warning:** `bpy.ops.wm.obj_export` defaults
    (forward −Z, up Y) rotate the frame on export, writing the axle
    along −Z instead of Y. Export with `forward_axis='Y'` and
    `up_axis='Z'` so the OBJ keeps the pack frame, and verify before
    finishing: the vertex span along OBJ Y must be the overall width
    (about 151.8 mm after the metre conversion), and the tire centres
    must differ only along Y.
  - STL and the standard renders are produced alongside the OBJ, as in
    round 1.
