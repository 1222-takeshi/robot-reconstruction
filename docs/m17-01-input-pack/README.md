# M17-01 Frozen input pack: base plate, tire and axle

This pack freezes the inputs for the AI CAD Modeling PoC (Issue #184).
Target parts: base plate x1, tire x2, axle x1, of the small two-wheel robot.
Any change to this pack requires a new version; PoC runs must cite the
version they used. Version: 1.

## Photo inputs

Source captures are the M9/M10 ARKit captures, frozen in
`configs/m10-frozen-inputs-v1.json` and `docs/m10-bakeoff-contract.md`.
The `.rrcapture` packages stay in the git-ignored `capture-data/`
directory on the capture machine and are never committed.

| Capture | Session ID | Robot orientation | Frames | RGB format | Package SHA-256 |
| --- | --- | --- | ---: | --- | --- |
| A | `b4a417d5-b249-44e9-9ae6-8ed232281ff7` | Upright | 420 | 1920 x 1440 JPEG | `ce3fb654af16d5af10dd06694895e7fc98783167ed9f43b0e860666fab3fe6da` |
| B | `423dca5c-3ff3-45c7-95df-219b666699b4` | Upside-down | 370 | 1920 x 1440 JPEG | `fb97b21ea36ece1671c18f1a610b2d84893cd5fd8479cbc9e1e4c466250e6d75` |

Capture A (upright) is the primary source for the plate top and the
plate-top parts; Capture B (upside-down) is the source for the underside,
motor and caster area. The two captures live in separate ARKit worlds and
are used as independent view sets, not as a fused scene.

View tiers are defined by the M10 frozen record (frame indices per tier
are listed in `configs/m10-frozen-inputs-v1.json`; the file stem of each
frame is its `frame_index`):

| Tier | Views per capture | Use in the PoC |
| --- | ---: | --- |
| small | 16 | Not used |
| medium | 32 | **Modelling input** |
| large | 64 | Reserved for a later version |
| full | 420 / 370 | Reference only |

The modelling input is the medium tier: 32 views from Capture A and 32
views from Capture B, at the original 1920 x 1440 resolution, unresized
and unrecompressed.

## Dimension table (modelling input)

All values in mm. Provenance tags: `measured` / `spec` /
`image-estimated` / `unknown`. The full source reference for every
value is recorded in the scorer-only file (`blind-dimensions.json`)
and is deliberately not cited in this modelling-facing document.

| Dimension | Value (mm) | Provenance |
| --- | ---: | --- |
| Tire diameter | 67.2 | measured |
| Tire width | 24.6 | measured |
| Overall width (outer tire faces) | 151.8 | measured |
| Plate width (at the tire cutouts) | 99.3 | measured |
| Plate length | 206.3 | measured |
| Plate end to tire, rear (short side) | 44.3 | measured |
| Plate end to tire, front (long side) | 94.3 | measured |
| Hub face spacing | 151.0 | measured |
| Hub diameter | withheld | measured |
| Plate top above axle centre | withheld | measured |
| Tire centre spacing | withheld | measured |

The three withheld dimensions are the blind dimensions for scoring.
Their values are recorded only in `blind-dimensions.json` in this
directory, which is a scorer-only file: it must not be given to a
modelling arm, and its values must not be quoted in modelling inputs,
prompts, or run logs. No new physical measurement is taken for this pack.

Operational rule: a modelling arm receives only the tables in this
README, as a standalone handout with the withheld values redacted.
The repository itself — including the M16-02 source files and
`blind-dimensions.json` — is not part of the arm's workspace.

Note on independence: tire centre spacing is arithmetically derivable
from overall width and tire width, both of which are modelling inputs.
It is therefore scored as a consistency check on the assembled
geometry, not as a fully independent blind dimension. Hub diameter
and plate-top height are the independent blind dimensions.

## Unknown and image-estimated items

| Item | Provenance | Rule |
| --- | --- | --- |
| Plate thickness | unknown | Must not be fixed from photos; leave as a free parameter and record the chosen value |
| Plate corner radius; wider front/rear plate sections (about 110 mm wide in photos) | image-estimated | Visual cue only, never a dimensional constraint |
| Front 2x2 screw-head pitch (about 28 x 20 mm in photos) | image-estimated | Mating dimensions are fixed only from measured values (project rule since M13) |
| Motor, gearbox and caster geometry | unknown | Out of PoC scope except as spatial context |

The image-estimated approximations above are recorded observations
from the M16-02 photo review. They are not part of the dimension
table, must not be used as constraints, and are excluded from the
scoring targets in the rubric.

## Coordinates and units

- External unit: **mm** everywhere (tables, reports, extracted values).
- Origin: midpoint of the axle centre line.
- X: plate long direction; the longer plate end (front) is +X.
- Y: axle direction.
- Z: up; the plate top is at +Z from the axle centre by the (withheld)
  plate-top dimension.
- Blender internal unit is metres: authoring scripts convert mm to m
  by multiplying by 0.001, and every extracted or reported value is
  converted back to mm before comparison. A model whose bounding box
  is three orders of magnitude off is a unit error, not a near miss.

## Artifact safety

No image, point-cloud, or mesh binaries are committed. This pack
contains only definitions, tables, and hashes; capture packages and
derived datasets remain git-ignored, as in M9-M16.
