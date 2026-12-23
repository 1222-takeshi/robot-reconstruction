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
candidate_log.json recording the source files and their SHA-256.

Run inside Blender (background mode):

    blender --background --python render_candidate.py -- \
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
                        "BasePlate, Tire_Left, Tire_Right and Axle")
    args = p.parse_args(argv)
    specs = {}
    for item in args.part:
        name, sep, path = item.partition("=")
        if not sep:
            p.error(f"--part expects NAME=PATH, got {item!r}")
        specs[name] = path
    args.part_specs = specs
    return args


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    args = parse_args()
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    with open(args.selection) as f:
        selection = json.load(f)
    here = os.path.dirname(os.path.abspath(__file__))
    rv = load_library(os.path.join(here, "render_views.py"))
    objects = ci.import_parts(args.part_specs, args.unit)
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
                   "parts": {name: {"file": os.path.basename(path),
                                    "sha256": sha256(path)}
                             for name, path in
                             sorted(args.part_specs.items())}},
                  f, indent=1)
    print(f"RENDER_CANDIDATE_DONE views={len(logs)} out={out}")


main()
