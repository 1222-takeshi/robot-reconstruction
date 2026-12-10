# M17-04 Practical model of the robot base — results (Issue #187)

## Purpose

Turn the PoC round-2 adopted script (Issue #194, `scripts/m17_poc/build_model.py`,
run L1) into the maintained, regenerable model of the robot base
(base plate + two tires with hubs + axle): the A2 deliverable of the
M17 AI CAD Modeling phase.

## Deliverable

- `scripts/m17_model/build_robot_base.py` — the maintained model script.
  Derived from the adopted PoC script with **no geometry changes**: the
  code from the tessellation constant onward is byte-identical to the
  source script. What changed is the documentation layer:
  - a header stating the frame, units, outputs, the regeneration
    procedure and the override interface
    (`--plate-length-mm`, `--tire-diameter-mm`, `--out-dir`);
  - the parameter table reorganised by provenance. Every dimension is
    tagged `[measured]` (M16-02 physical measurements, with the M12
    or M16-02 source item), `[derived]`, `[provisional]` or
    `[estimated]`
    (photograph estimates, visual only).
  - The hub diameter is the outer diameter of the yellow hub disc,
    52.0 mm (pinned definition, handout v2), explicitly distinguished
    from the centre boss (14.0 mm, estimated). The plate is anchored
    by its top face at 13.2 mm above the axle centre line.
  - Plate thickness (3.0 mm) is **not** in the M16-02 measurement set;
    it stays a `[provisional]` placeholder and must be replaced by a
    measurement before any mating part or jig is designed against it.
- Outputs (in `--out-dir`): `model.stl`, `model.obj` (metres, one `o`
  record per part: BasePlate, Tire_Left, Tire_Right, Axle) plus its
  `model.mtl` sidecar, and the three fixed renders `view_iso.png`,
  `view_top.png`, `view_side.png`.
  The script prints `EXTRACTED_JSON` measured back from the geometry.

## Verification — deterministic gate (repo scorer)

The final script was run through the repository scorer
(`scripts/m17_scorer/score_run.py`, verified byte-identical to the
round-2 scorer copy) on DGX with the Blender 4.0.2 wrapper
(`~/rr185-run/run-blender.sh`):

| Sub-check | Result |
| --- | --- |
| 1 rerun clean | pass |
| 2 perturbation regeneration (plate length +10 mm, tire diameter +4 mm; per-dimension expected changes) | pass |
| 3 critical dimensions | pass |
| 4 valid geometry (0 non-manifold edges, 0 degenerate faces, positive volumes, all parts) | pass |
| 5a parts present | pass |
| 5b no interpenetration (only the permitted axle–tire coaxial overlaps, 96 BVH pairs each side) | pass |
| 5c axle coaxial (pinned axes) | pass |
| 6 OBJ export conformance (metres, separate `o` records) | pass |
| **Gate** | **PASS** |

Extracted dimensions vs reference values (mm):

| Dimension | Reference | Extracted | Error |
| --- | ---: | ---: | ---: |
| tire_diameter | 67.2 | 67.2 | 0.0 |
| tire_width | 24.6 | 24.6 | 0.0 |
| overall_width | 151.8 | 151.8 | 0.0 |
| plate_width | 99.3 | 99.3 | 0.0 |
| plate_length | 206.3 | 206.3 | 0.0 |
| plate_end_to_tire_rear | 44.3 | 44.55 | +0.25 |
| plate_end_to_tire_front | 94.3 | 94.55 | +0.25 |
| hub_face_spacing | 151.0 | 151.0 | 0.0 |
| hub_diameter | 52.0 | 52.0 | 0.0 |
| plate_top_above_axle | 13.2 | 13.2 | 0.0 |
| tire_centre_spacing (consistency) | 127.2 ([derived]; direct reading 128.7, M12-01 D08) | 127.2 | 0.0 |

The two +0.25 mm end-gap errors are the known closure split: the
measured end gaps and tire diameter sum to 205.8 mm against the
measured plate length of 206.3 mm, and the script distributes the
0.5 mm discrepancy evenly between the two ends (same behaviour as the
adopted PoC script; within the gate band).

Part volumes from the geometry check: BasePlate 64,271 mm³,
Tire_Left / Tire_Right 51,104 mm³ each, Axle 3,387 mm³.

## Model artefacts (DGX, binaries stay out of git)

Generated on DGX in `~/m17model/` by running the final script
(2026-12-08). SHA-256 (of the current generation; the geometry
 exports `model.stl` / `model.obj` / `model.mtl` are byte-identical
 across regenerations, while the PNG renders are not byte-stable
 between runs — their sizes are):

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| model.stl | 270,084 | `b4ce4a7bf6f09c921e2398f04997122c03ad6587481117f55286e749205e7966` |
| model.obj | 202,709 | `7bc5b350172f723cf206e92235aa025919a0d1f6ec05c3923314517567b8ac55` |
| model.mtl | 785 | `e57ec3c300cebab31769c074642d73a3821a5430cdcf6819b0a1a8501c3948d7` |
| view_iso.png | 210,779 | `343c502f76d83370fbc8cf498525269583a1b9ae43b2bd8964a7a168e7d7ee5b` |
| view_top.png | 220,548 | `abb5be18bfee4ee5ab34c50310ae847683b0b61d407903c3f40252beddca0f75` |
| view_side.png | 165,125 | `2b19a194553684e0edabc88ee3befdcb14670cb08d46cd5c920f7a0bdd9f547e` |

## Render vs photograph (qualitative)

The iso render was compared with the frozen Capture A photographs
used in the PoC reviews. Consistent: the overall layout and
proportions; the plate spanning both tires with the narrow section at
the tire cutouts; the yellow hub discs (at the measured 52.0 mm
outer diameter) with five spokes and a centre boss; the tire width
and stance.

Known limitations (visual gaps, recorded honestly; none of them is a
gate dimension):

- The plate outline is simplified. (Updated in M17-11: the rear end
  now follows the shallow crescent outline adopted from the M17-10
  variant — a circular arc through the measured rear apex — instead
  of the flat rear segment in the original M17-04 model; see
  docs/m17-10-results/README.md.) The real rear section is also
  pierced by slots and small holes; those are still not modelled in
  the maintained model (they remain in the M17-10 variant script
  only), and the rest of the outline remains an
  arc-plus-rounded-corners approximation.
- Tire tread is not modelled: the real tires carry a chevron tread;
  the model has a smooth tread band with shoulder chamfers only.
- Plate-top / underside equipment is not modelled: motors and
  gearboxes, caster, battery box, electronics and wiring are out of
  scope for this issue (plate-top parts are Issue #188).
- Colours are flat approximations of the real materials (the real
  plate is a translucent acrylic); no texture or surface finish is
  claimed.
- Plate thickness is provisional (see above), so the side profile of
  the plate is not yet a measured claim.

## Reproduction

```bash
# gate (from the repository root, on the DGX Blender environment)
mkdir -p /tmp/run187 && cp scripts/m17_model/build_robot_base.py /tmp/run187/build_model.py
python3 scripts/m17_scorer/score_run.py /tmp/run187 /tmp/run187/gate.json

# artefacts
~/rr185-run/run-blender.sh --background --python-exit-code 1 \
    --python scripts/m17_model/build_robot_base.py -- --out-dir ~/m17model
```
