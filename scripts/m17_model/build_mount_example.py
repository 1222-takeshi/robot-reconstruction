"""Example fitted add-on: raised sensor mounting plate (M17-05).

A design example fitted against the maintained robot model
(scripts/m17_model/build_robot_base.py + build_robot_top.py): two feet
and posts stand on the plate top in the front plate section, clear of
the battery box and the control board, and carry a horizontal frame
plate whose central window is the sensor aperture.

Fit interface (the only contact with the real robot):
  - the feet stand on the plate top plane, +13.2 mm above the axle
    centre [measured, M16-02 plate-height measurement];
  - the foot footprint lies inside the plate outline. The feet stay
    within |y| <= 38 mm, i.e. inside even the measured narrow plate
    width (99.3 mm at the tire cutouts), so the footprint does not
    depend on the [estimated] wider front/rear section width;
  - NO screw holes are made in the feet. The only screw pattern on the
    plate in the record is the front 2x2 screw heads, whose pitch
    (about 28 x 20 mm) is [estimated] from photographs and marked
    "needs measurement" in M16-02. Under the project rule, mating
    dimensions are fixed only from measured values, so this example
    assumes bonding or clamping; holes may be added only after that
    pitch is measured. See the verify-before-printing list in
    docs/m17-05-results/README.md.

All mount dimensions below are design choices of this example (tag
[design]); they are not measurements of the real robot. The obstacle
boxes used for the clearance checks are the [estimated] equipment
bounds from build_robot_top.py, repeated here so this script stays
standalone; clearances against them are therefore indicative, not
measured guarantees.

Target: Blender 4.0.2, background mode, e.g.
  ~/rr185-run/run-blender.sh --background --python-exit-code 1 \
      --python scripts/m17_model/build_mount_example.py -- --out-dir out
Overrides: --out-dir.

Outputs in --out-dir: mount.stl, mount.obj (separate `o` record per
part) plus its mount.mtl sidecar, and view_iso.png / view_top.png.
The script prints EXTRACTED_JSON (per-part bounds) and FIT_JSON
(footprint, seating and clearance checks measured back from the built
geometry).
"""
import argparse
import json
import os
import sys

import bmesh
import bpy
from mathutils import Euler, Vector


def load_base():
    """Load build_robot_base.py as a library (entry-point call removed)."""
    here = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else ""
    candidates = [os.path.join(here, "build_robot_base.py"),
                  os.path.join(os.getcwd(), "scripts/m17_model/build_robot_base.py")]
    path = next((p for p in candidates if os.path.exists(p)), None)
    if path is None:
        raise FileNotFoundError("build_robot_base.py not found next to this script")
    lines = open(path).read().splitlines()
    while lines and lines[-1].strip() in ("", "main()"):
        lines.pop()
    ns = {"__name__": "build_robot_base", "__file__": path}
    exec(compile("\n".join(lines), path, "exec"), ns)
    return ns


B = load_base()
MM = B["MM"]
PLATE_TOP_MM = B["PLATE_TOP_ABOVE_AXLE_MM"]  # [measured] +13.2, fit interface

# ---------------- mount parameter table (mm) ----------------
# All values are [design] choices of this example unless tagged otherwise.
FOOT_X_MM = 20.0          # [design] foot pad length along X
FOOT_Y_MM = 16.0          # [design] foot pad width along Y
FOOT_H_MM = 3.0           # [design] foot pad thickness
FOOT_CENTRE_X_MM = 66.0   # [design] front plate section, ahead of the battery box
FOOT_CENTRE_Y_MM = 30.0   # [design] feet at y = +/-30 (footprint |y| <= 38)
POST_X_MM = 10.0          # [design]
POST_Y_MM = 10.0          # [design]
POST_TOP_MM = 58.2        # [design] post top / frame underside, absolute Z
FRAME_H_MM = 4.0          # [design] frame plate thickness
FRAME_X0_MM = 46.0        # [design] frame outer outline
FRAME_X1_MM = 86.0        # [design]
FRAME_Y_MM = 90.0         # [design] frame outer width (+/-45)
WINDOW_X0_MM = 58.0       # [design] sensor window (aperture)
WINDOW_X1_MM = 74.0       # [design]
WINDOW_Y_MM = 28.0        # [design] window width (+/-14)

# [estimated] obstacle bounds from build_robot_top.py (x0, x1, y0, y1),
# used for clearance checks only.
OBSTACLES = {
    "BatteryBox": (-28.0, 28.0, -46.0, 46.0),
    "ControlBoard": (-70.5, -19.5, -25.5, -4.5),
    "ConnectorBlock": (-52.0, -38.0, 2.0, 14.0),
}


def box(bm, x0, x1, y0, y1, z0, z1, mat=0):
    B["add_prism"](bm, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], z0, z1,
                   lambda x, y, z: (x, y, z), mat)


def build_foot_post(name, side):
    bm = bmesh.new()
    cx, cy = FOOT_CENTRE_X_MM, side * FOOT_CENTRE_Y_MM
    box(bm, cx - FOOT_X_MM / 2, cx + FOOT_X_MM / 2,
        cy - FOOT_Y_MM / 2, cy + FOOT_Y_MM / 2,
        PLATE_TOP_MM, PLATE_TOP_MM + FOOT_H_MM, 0)
    box(bm, cx - POST_X_MM / 2, cx + POST_X_MM / 2,
        cy - POST_Y_MM / 2, cy + POST_Y_MM / 2,
        PLATE_TOP_MM + FOOT_H_MM, POST_TOP_MM, 0)
    return B["make_object"](name, bm,
                            [B["material"]("Mount_Print", (0.75, 0.75, 0.78))])


def build_frame():
    bm = bmesh.new()
    z0, z1 = POST_TOP_MM, POST_TOP_MM + FRAME_H_MM
    hy, wy = FRAME_Y_MM / 2, WINDOW_Y_MM / 2
    box(bm, WINDOW_X1_MM, FRAME_X1_MM, -hy, hy, z0, z1, 0)   # front rail
    box(bm, FRAME_X0_MM, WINDOW_X0_MM, -hy, hy, z0, z1, 0)   # rear rail
    box(bm, WINDOW_X0_MM, WINDOW_X1_MM, wy, hy, z0, z1, 0)   # side rail +Y
    box(bm, WINDOW_X0_MM, WINDOW_X1_MM, -hy, -wy, z0, z1, 0)  # side rail -Y
    return B["make_object"]("MountTopFrame", bm,
                            [B["material"]("Mount_Print", (0.75, 0.75, 0.78))])


def point_in_polygon(x, y, poly):
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            if x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                inside = not inside
    return inside


def render_mount(out_dir, objects):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x, scene.render.resolution_y = 640, 480
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.view_settings.view_transform = "Standard"
    scene.world = bpy.data.worlds.new("Plain")
    scene.world.color = (0.75, 0.75, 0.75)
    cam_data = bpy.data.cameras.new("Cam")
    cam_data.type = "ORTHO"
    cam = bpy.data.objects.new("Cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    pts = [o.matrix_world @ v.co for o in objects for v in o.data.vertices]
    ctr = sum(pts, Vector()) / len(pts)
    for name, direction in (("view_iso", (1, -1, 0.7)), ("view_top", (0, 0, 1))):
        d = Vector(direction).normalized()
        q = Euler((0, 0, 0)).to_quaternion() if name == "view_top" \
            else d.to_track_quat("Z", "Y")
        cam.location = ctr + d * 1.0
        cam.rotation_euler = q.to_euler()
        local = [q.inverted() @ (p - ctr) for p in pts]
        cam_data.ortho_scale = 2.15 * max(
            max(abs(p.x) for p in local), max(abs(p.y) for p in local) * 640 / 480)
        scene.render.filepath = os.path.join(out_dir, name + ".png")
        bpy.ops.render.render(write_still=True)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out-dir", default="out")
    args = p.parse_args(argv)
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    objects = [build_foot_post("MountFootPost_Left", +1),
               build_foot_post("MountFootPost_Right", -1),
               build_frame()]
    bpy.context.view_layer.update()

    outline = B["plate_outline"](B["PLATE_LENGTH_MM"], B["TIRE_DIAMETER_MM"])
    info, fit = {}, {}
    mount_x = [1e9, -1e9]
    mount_y = [1e9, -1e9]
    for ob in objects:
        lo, hi = B["bounds"](B["world_verts"](ob))
        info[ob.name] = {"bounds_mm": {"min": [round(v, 3) for v in lo],
                                       "max": [round(v, 3) for v in hi]}}
        mount_x = [min(mount_x[0], lo[0]), max(mount_x[1], hi[0])]
        mount_y = [min(mount_y[0], lo[1]), max(mount_y[1], hi[1])]
    feet_ok, bottom_ok = True, True
    feet_max_abs_y = 0.0
    for name in ("MountFootPost_Left", "MountFootPost_Right"):
        ob = bpy.data.objects[name]
        lo, hi = B["bounds"](B["world_verts"](ob))
        feet_max_abs_y = max(feet_max_abs_y, abs(lo[1]), abs(hi[1]))
        # foot pad corners: use the pad extent, not the narrower post
        pad = [(FOOT_CENTRE_X_MM - FOOT_X_MM / 2, lo[1]),
               (FOOT_CENTRE_X_MM + FOOT_X_MM / 2, lo[1]),
               (FOOT_CENTRE_X_MM - FOOT_X_MM / 2, lo[1] + FOOT_Y_MM),
               (FOOT_CENTRE_X_MM + FOOT_X_MM / 2, lo[1] + FOOT_Y_MM)]
        feet_ok &= all(point_in_polygon(x, y, outline) for x, y in pad)
        bottom_ok &= abs(lo[2] - PLATE_TOP_MM) < 1e-6
        fit[name] = {"foot_bottom_mm": round(lo[2], 3),
                     "foot_top_of_frame_mm": round(hi[2], 3)}
    fit["footprint_inside_plate"] = feet_ok
    fit["feet_on_plate_top_plane"] = bottom_ok
    fit["feet_max_abs_y_mm"] = round(feet_max_abs_y, 3)
    fit["frame_max_abs_y_mm"] = round(max(abs(v) for v in mount_y), 3)
    fit["clearances_mm"] = {}
    for name, (x0, x1, y0, y1) in OBSTACLES.items():
        dx = max(x0 - mount_x[1], mount_x[0] - x1, 0.0)
        dy = max(y0 - mount_y[1], mount_y[0] - y1, 0.0)
        fit["clearances_mm"][name] = round((dx * dx + dy * dy) ** 0.5, 3) \
            if dx or dy else 0.0

    obj_path = os.path.join(out, "mount.obj")
    bpy.ops.wm.obj_export(filepath=obj_path, forward_axis="Y", up_axis="Z",
                          global_scale=1.0)
    parts = set()
    with open(obj_path) as f:
        for line in f:
            if line.startswith("o "):
                parts.add(line[2:].strip())
    assert parts == {"MountFootPost_Left", "MountFootPost_Right",
                     "MountTopFrame"}, parts
    print(f"OBJ_CHECK: parts={sorted(parts)}")
    bpy.ops.export_mesh.stl(filepath=os.path.join(out, "mount.stl"),
                            axis_forward="Y", axis_up="Z", global_scale=1.0)
    render_mount(out, objects)
    print("EXTRACTED_JSON: " + json.dumps(info))
    print("FIT_JSON: " + json.dumps(fit))


main()
