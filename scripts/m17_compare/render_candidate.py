"""Render an external candidate model from the selected ARKit poses.

Companion to render_views.py for the Claude 3D Builds comparison
(Issue #728): instead of building the maintained model from its
scripts, this imports a candidate's per-part mesh files through
candidate_import.py (unit conversion and axis convention only, as
pre-registered) and then reuses render_views.py's scene setup, camera
placement and ID-colour pass unchanged, so the renders feed the
existing compare.py with --model-variant base.

Writes the same artefacts as render_views.py (bbox.json,
render_log.json, per-frame render_all/render_id PNGs) plus
candidate_log.json recording the source files, their SHA-256, the
missing parts and the frame check.  A "frame_check" of "passed" means all
applicable checks succeeded.  Some directions may be unverifiable when
parts listed in "missing_parts" are absent.

Missing parts are left out of the renders.  A single "Combined" mesh is
rejected, because the cycle's part-ID pass needs separate parts.  A
failure of the prescribed origin, tire side or orientation checks stops
rendering.  These checks can miss arbitrary-angle pose errors.

Run inside Blender (background mode):

    blender --background --python-exit-code 1 \
        --python render_candidate.py -- \
        --selection <selection.json> --out-dir <dir> --unit mm \
        --part BasePlate=<file.stl> --part Tire_Left=<file.stl> \
        --part Tire_Right=<file.stl> --part Axle=<file.stl>
"""
import argparse
import hashlib
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import candidate_geometry as cg
import candidate_import as ci


def load_library(path):
    """Execute render_views.py with its trailing main() call removed."""
    lines = open(path).read().splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines or lines[-1].strip() != "main()":
        raise RuntimeError(f"{path} does not end with main(); "
                           "refusing to load it as a library")
    lines.pop()
    ns = {"__name__": "render_views", "__file__": path}
    exec(compile("\n".join(lines), path, "exec"), ns)
    return ns


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--selection", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--unit", choices=sorted(ci.UNIT_SCALE), default="mm")
    p.add_argument("--part", action="append", required=True,
                   metavar="NAME=PATH",
                   help="candidate mesh file per base part; repeat for "
                        "each of BasePlate, Tire_Left, Tire_Right and "
                        "Axle that exists")
    args = p.parse_args(argv)
    try:
        args.part_specs = cg.parse_part_specs(args.part)
    except ValueError as e:
        p.error(str(e))
    return args


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    args = parse_args()
    if cg.COMBINED_NAME in args.part_specs:
        raise ValueError("a single Combined mesh cannot be rendered: the "
                         "part-ID colour pass needs one mesh per part")
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    with open(args.selection) as f:
        selection = json.load(f)
    here = os.path.dirname(os.path.abspath(__file__))
    rv = load_library(os.path.join(here, "render_views.py"))
    objects = ci.import_parts(args.part_specs, args.unit)
    checked = cg.check_frame({name: ci.points_mm(ob)
                              for name, ob in objects.items()})
    scene = rv["setup_scene"]()
    with open(os.path.join(out, "bbox.json"), "w") as f:
        json.dump(rv["model_bbox"](objects), f, indent=1)
    logs = [{"model_variant": "base",
             **rv["render_view"](scene, objects, view, out)}
            for view in selection["selected"]]
    with open(os.path.join(out, "render_log.json"), "w") as f:
        json.dump(logs, f, indent=1)
    with open(os.path.join(out, "candidate_log.json"), "w") as f:
        json.dump({"unit": args.unit,
                   "missing_parts": cg.missing_parts(objects),
                   "frame_check": "passed" if checked else "not_checked",
                   "parts": {name: {"file": os.path.basename(path),
                                    "sha256": sha256(path)}
                             for name, path in
                             sorted(args.part_specs.items())}},
                  f, indent=1)
    print(f"RENDER_CANDIDATE_DONE views={len(logs)} out={out}")


main()
