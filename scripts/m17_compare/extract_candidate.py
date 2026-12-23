"""Extract the 11 registered dimensions from a candidate model.

Companion to render_candidate.py for the Claude 3D Builds comparison
(Issue #728).  The candidate is imported through candidate_import.py
(unit conversion and axis convention only), and the 11 items of
docs/m17-3dbuilds-01-preregistration/README.md section 2.1 are measured
from the imported geometry with the same definitions as
build_robot_base.extract(), with one exception: extract() selects the
hub vertices by material name, which a mesh file does not carry, so
the two hub items use the geometric definition below, fixed here
before any 3D Builds output exists.

Hub definition (geometric): in each tire, take the vertices whose
radial distance from the axle axis (through the tire's bounding-box
centre, along Y) lies in the band 20--25 mm, strictly inside the hub
disc radius (26 mm).  The band holds the disc face annulus's inner
vertices and stays clear of the tread band (33.6 mm); using radii
strictly inside the disc also keeps the disc's boundary ring out of
the face detection, because that ring is shared with the tire body,
which reaches the tire's outer sidewall plane.  The outermost band
plane is the hub face plane; the hub face spacing is the distance
between the two tires' hub face planes; the hub diameter is twice
the largest radial distance among vertices within 0.3 mm of a hub
face plane and at radial distance >= 15 mm, averaged over both
sides (mirroring extract()).  If a tire has no vertices in the band,
both hub items are reported as null with the reason recorded, i.e.
"not extractable", never as 0.0.

Output: a JSON file mapping each registered item name to its value in
mm (or null), plus a "notes" list.  Run inside Blender:

    blender --background --python extract_candidate.py -- \
        --unit mm --out <extracted.json> \
        --part BasePlate=<file.stl> --part Tire_Left=<file.stl> \
        --part Tire_Right=<file.stl> --part Axle=<file.stl>
"""
import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import candidate_import as ci

HUB_BAND_MM = (20.0, 25.0)
HUB_FACE_TOL_MM = 0.3
HUB_MIN_RADIAL_MM = 15.0


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--unit", choices=sorted(ci.UNIT_SCALE), default="mm")
    p.add_argument("--part", action="append", required=True,
                   metavar="NAME=PATH")
    args = p.parse_args(argv)
    specs = {}
    for item in args.part:
        name, sep, path = item.partition("=")
        if not sep:
            p.error(f"--part expects NAME=PATH, got {item!r}")
        specs[name] = path
    args.part_specs = specs
    return args


def world_verts_mm(ob):
    return [(ob.matrix_world @ v.co) * 1000.0 for v in ob.data.vertices]


def bounds(pts):
    return ([min(p[i] for p in pts) for i in range(3)],
            [max(p[i] for p in pts) for i in range(3)])


def width_at_x(plate_pts, plate_edges, x):
    ys = []
    for i, j in plate_edges:
        a, b = plate_pts[i], plate_pts[j]
        if (a.x - x) * (b.x - x) <= 0 and a.x != b.x:
            ys.append(a.y + (b.y - a.y) * (x - a.x) / (b.x - a.x))
    return max(ys) - min(ys)


def hub_measure(tire_pts, centre, side):
    """(face_y, diameter) for one tire, or None if the band is empty."""
    band = []
    for p in tire_pts:
        r = math.hypot(p.x - centre[0], p.z - centre[2])
        if HUB_BAND_MM[0] <= r <= HUB_BAND_MM[1]:
            band.append((r, p.y))
    if not band:
        return None
    face_y = (max(y for _, y in band) if side > 0
              else min(y for _, y in band))
    radii = []
    for p in tire_pts:
        r = math.hypot(p.x - centre[0], p.z - centre[2])
        if abs(p.y - face_y) <= HUB_FACE_TOL_MM \
                and r >= HUB_MIN_RADIAL_MM:
            radii.append(r)
    if not radii:
        return None
    return face_y, 2.0 * max(radii)


def extract(objects):
    pts = {name: world_verts_mm(ob) for name, ob in objects.items()}
    plate = objects["BasePlate"]
    plo, phi = bounds(pts["BasePlate"])
    tlo, thi = bounds(pts["Tire_Left"])
    rlo, rhi = bounds(pts["Tire_Right"])
    alo, ahi = bounds([p for ps in pts.values() for p in ps])
    centres = {}
    for name in ("Tire_Left", "Tire_Right", "Axle"):
        lo, hi = bounds(pts[name])
        centres[name] = [(a + b) / 2 for a, b in zip(lo, hi)]
    edges = [(e.vertices[0], e.vertices[1]) for e in plate.data.edges]
    values = {
        "tire_diameter": thi[0] - tlo[0],
        "tire_width": thi[1] - tlo[1],
        "overall_width": ahi[1] - alo[1],
        "plate_width": width_at_x(pts["BasePlate"], edges,
                                  centres["Axle"][0]),
        "plate_length": phi[0] - plo[0],
        "plate_end_to_tire_rear": min(tlo[0], rlo[0]) - plo[0],
        "plate_end_to_tire_front": phi[0] - max(thi[0], rhi[0]),
        "plate_top_above_axle": phi[2] - centres["Axle"][2],
        "tire_centre_spacing": abs(centres["Tire_Left"][1]
                                   - centres["Tire_Right"][1]),
    }
    notes = []
    left = hub_measure(pts["Tire_Left"], centres["Tire_Left"], +1)
    right = hub_measure(pts["Tire_Right"], centres["Tire_Right"], -1)
    if left is not None and right is not None:
        values["hub_face_spacing"] = left[0] - right[0]
        values["hub_diameter"] = (left[1] + right[1]) / 2
    else:
        values["hub_face_spacing"] = None
        values["hub_diameter"] = None
        notes.append("hub items not extractable: no tire vertices in "
                     "the 20-25 mm radial band on at least one side")
    ordered = ["tire_diameter", "tire_width", "overall_width",
               "plate_width", "plate_length", "plate_end_to_tire_rear",
               "plate_end_to_tire_front", "hub_face_spacing",
               "hub_diameter", "plate_top_above_axle",
               "tire_centre_spacing"]
    return {"extracted_mm": {k: (round(values[k], 3)
                                 if values[k] is not None else None)
                             for k in ordered},
            "notes": notes}


def main():
    args = parse_args()
    objects = ci.import_parts(args.part_specs, args.unit)
    result = extract(objects)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)),
                exist_ok=True)
    result["unit_input"] = args.unit
    with open(os.path.abspath(args.out), "w") as f:
        json.dump(result, f, indent=1)
    print("EXTRACT_CANDIDATE_JSON: " + json.dumps(result))


main()
