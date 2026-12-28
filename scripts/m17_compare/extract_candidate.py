"""Extract the 11 registered dimensions from a candidate model.

Companion to render_candidate.py for the Claude 3D Builds comparison
(Issue #728).  The candidate is imported through candidate_import.py
(unit conversion and axis convention only), and the 11 items of
docs/m17-3dbuilds-01-preregistration/README.md section 2.1 are measured
by candidate_geometry.extract_dimensions().

The items mean the same as in build_robot_base.extract(), but the two
hub items are not measured the same way: extract() takes all vertices of
the hub material.  The candidate side does not use material names
(STL carries none, and OBJ material assignments are not read), so it
uses the geometric definition in candidate_geometry.py.
The two agreed on a proxy input equivalent to the maintained model; that
does not show they agree on other shapes.

An item whose parts are missing is null ("not extractable", never 0.0)
and the reason is recorded in "notes".  A "Combined" mesh gives null for
all items.  A failed frame check stops the script with an error before
it writes output.

Output: a JSON file with "extracted_mm" (item name to mm or null),
"notes", "missing_parts", and "unit_input".  If a tire or axle is present
and the frame check succeeds, the output includes "frame_check": "passed".
The check covers the prescribed origin, tire side and orientation tests
for the available parts and can miss arbitrary-angle pose errors.

Run inside Blender:

    blender --background --python-exit-code 1 \
        --python extract_candidate.py -- --unit mm --out <extracted.json> \
        --part BasePlate=<file.stl> --part Tire_Left=<file.stl> \
        --part Tire_Right=<file.stl> --part Axle=<file.stl>
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import candidate_geometry as cg
import candidate_import as ci


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--unit", choices=sorted(ci.UNIT_SCALE), default="mm")
    p.add_argument("--part", action="append", required=True,
                   metavar="NAME=PATH")
    args = p.parse_args(argv)
    try:
        args.part_specs = cg.parse_part_specs(args.part)
    except ValueError as e:
        p.error(str(e))
    return args


def extract(objects):
    pts = {name: ci.points_mm(ob) for name, ob in objects.items()}
    edges = []
    if "BasePlate" in objects:
        edges = [tuple(e.vertices)
                 for e in objects["BasePlate"].data.edges]
    values, notes = cg.extract_dimensions(pts, edges)
    result = {"extracted_mm": {k: (round(v, 3) if v is not None else None)
                               for k, v in values.items()},
              "notes": notes,
              "missing_parts": cg.missing_parts(pts)}
    if cg.part_centres(pts):
        result["frame_check"] = "passed"
    return result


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
