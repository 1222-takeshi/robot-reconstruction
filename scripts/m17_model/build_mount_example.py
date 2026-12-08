"""Example fitted add-on: raised sensor mounting plate (M17-05).

A design example fitted against the maintained robot model
(scripts/m17_model/build_robot_base.py + build_robot_top.py): two feet
and posts stand on the plate top in the front plate section, clear of
the battery box and the control board, and carry a horizontal frame
plate whose central window is the sensor aperture. The feet, posts
and frame rails are boolean-unioned into a single solid
(`SensorMount`), so the exported STL is one watertight shell with no
internal contact faces; the script asserts that (0 non-manifold
edges) on every run.

Fit interface (the only contact with the real robot):
  - the feet stand on the plate top plane, +13.2 mm above the axle
    centre [measured, M16-02 plate-height measurement];
  - the foot footprint lies inside the plate outline. The feet stay
    within |y| <= 38 mm, i.e. inside even the measured narrow plate
    width (99.3 mm at the tire cutouts), so the footprint does not
    depend on the [estimated] wider front/rear section width;
  - NO screw holes are made in the feet. The only screw pattern on
    the plate in the record is the front 2x2 screw heads, whose pitch
    (about 28 x 20 mm) is [estimated] from photographs and marked
    "needs measurement" in M16-02. Under the project rule, mating
    dimensions are fixed only from measured values, so this example
    assumes bonding or clamping; holes may be added only after that
    pitch is measured, and the seating patches have been checked
    clear of obstructions. See the verify-before-printing list in
    docs/m17-05-results/README.md.

All mount dimensions below are design choices of this example (tag
[design]); they are not measurements of the real robot. The obstacle
boxes used for the clearance checks are the full [estimated]
equipment bounds exported by build_robot_top.py (battery box
including its strap), repeated here so this script stays standalone;
clearances against them are therefore indicative, not measured
guarantees. Clearances are 2D gaps between the axis-aligned XY
bounding rectangles of the whole mount (frame included) and of each
obstacle.

Target: Blender 4.0.2, background mode, e.g.
  ~/rr185-run/run-blender.sh --background --python-exit-code 1 \
      --python scripts/m17_model/build_mount_example.py -- --out-dir out
Overrides: --out-dir.

Outputs in --out-dir: mount.stl, mount.obj (single `o` record,
`SensorMount`) plus its mount.mtl sidecar, and view_iso.png /
view_top.png. The script prints EXTRACTED_JSON (unioned-mesh
quantities) and FIT_JSON (footprint, seating and clearance checks
measured back from the built geometry).
"""
import argparse
import json
import os
import sys

import bmesh
import bpy
from mathutils import Euler, Vector


def load_base():
    """Load build_robot_base.py as a library (entry-point call removed).

    Refuses to load anything whose last non-empty line is not exactly
    the expected bare ``main()`` call, so a reformatted base can never
    run silently at import.
    """
    here = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else ""
    candidates = [os.path.join(here, "build_robot_base.py"),
                  os.path.join(os.getcwd(), "scripts/m17_model/build_robot_base.py")]
    path = next((p for p in candidates if os.path.exists(p)), None)
    if path is None:
        raise FileNotFoundError("build_robot_base.py not found next to this script")
    lines = open(path).read().splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines or lines[-1].strip() != "main()":
        raise RuntimeError(
            "build_robot_base.py does not end with the expected main() call; "
            "refusing to load it as a library")
    lines.pop()
    ns = {"__name__": "build_robot_base", "__file__": path}
    exec(compile("\n".join(lines), path, "exec"), ns)
    return ns


B = load_base()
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
POST_EMBED_MM = 1.0       # [design] post reaches 1 mm into the frame (union)
FRAME_BOTTOM_MM = 58.2    # [design] frame underside, absolute Z
FRAME_H_MM = 4.0          # [design] frame plate thickness
FRAME_X0_MM = 46.0        # [design] frame outer outline
FRAME_X1_MM = 86.0        # [design]
FRAME_Y_MM = 90.0         # [design] frame outer width (+/-45)
WINDOW_X0_MM = 58.0       # [design] sensor window (aperture)
WINDOW_X1_MM = 74.0       # [design]
WINDOW_Y_MM = 28.0        # [design] window width (+/-14)

# [estimated] full equipment bounds from build_robot_top.py
# (x0, x1, y0, y1), used for clearance checks only. BatteryBox
# includes its strap (Y to +/-46.5).
OBSTACLES = {
    "BatteryBox": (-28.0, 28.0, -46.5, 46.5),
    "ControlBoard": (-58.5, -37.5, -33.5, 17.5),
    "ConnectorBlock": (-55.0, -41.0, 26.0, 38.0),
}


def box_object(name, x0, x1, y0, y1, z0, z1, mat):
    bm = bmesh.new()
    B["add_prism"](bm, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], z0, z1,
                   lambda x, y, z: (x, y, z))
    return B["make_object"](name, bm, [mat])


def union_into(target, other):
    """Boolean-union `other` into `target` (exact solver); removes `other`."""
    bpy.context.view_layer.objects.active = target
    mod = target.modifiers.new("union", "BOOLEAN")
    mod.operation = "UNION"
    mod.solver = "EXACT"
    mod.object = other
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(other, do_unlink=True)
    return target


def build_mount():
    mat = B["material"]("Mount_Print", (0.75, 0.75, 0.78))
    cx = FOOT_CENTRE_X_MM
    parts = []
    for side in (+1, -1):
        cy = side * FOOT_CENTRE_Y_MM
        parts.append(box_object(
            "_foot", cx - FOOT_X_MM / 2, cx + FOOT_X_MM / 2,
            cy - FOOT_Y_MM / 2, cy + FOOT_Y_MM / 2,
            PLATE_TOP_MM, PLATE_TOP_MM + FOOT_H_MM, mat))
        # the post starts at the plate top (embedded in the foot) and
        # reaches into the frame, so the union has no contact-only joints
        parts.append(box_object(
            "_post", cx - POST_X_MM / 2, cx + POST_X_MM / 2,
            cy - POST_Y_MM / 2, cy + POST_Y_MM / 2,
            PLATE_TOP_MM, FRAME_BOTTOM_MM + POST_EMBED_MM, mat))
    z0, z1 = FRAME_BOTTOM_MM, FRAME_BOTTOM_MM + FRAME_H_MM
    hy, wy = FRAME_Y_MM / 2, WINDOW_Y_MM / 2
    # rails overlap at the corners so the frame unions into one ring
    parts.append(box_object("_rail", WINDOW_X1_MM, FRAME_X1_MM, -hy, hy, z0, z1, mat))
    parts.append(box_object("_rail", FRAME_X0_MM, WINDOW_X0_MM, -hy, hy, z0, z1, mat))
    parts.append(box_object("_rail", FRAME_X0_MM, FRAME_X1_MM, wy, hy, z0, z1, mat))
    parts.append(box_object("_rail", FRAME_X0_MM, FRAME_X1_MM, -hy, -wy, z0, z1, mat))
    mount = parts[0]
    mount.name = "SensorMount"
    for other in parts[1:]:
        union_into(mount, other)
    return mount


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


def _orient(a, b, c):
    v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return 0.0 if abs(v) < 1e-12 else (1.0 if v > 0 else -1.0)


def _on_segment(a, b, p):
    return (min(a[0], b[0]) - 1e-9 <= p[0] <= max(a[0], b[0]) + 1e-9 and
            min(a[1], b[1]) - 1e-9 <= p[1] <= max(a[1], b[1]) + 1e-9)


def segments_intersect(a, b, c, d):
    o1, o2, o3, o4 = _orient(a, b, c), _orient(a, b, d), \
        _orient(c, d, a), _orient(c, d, b)
    if o1 != o2 and o3 != o4:
        return True
    return ((o1 == 0 and _on_segment(a, b, c)) or
            (o2 == 0 and _on_segment(a, b, d)) or
            (o3 == 0 and _on_segment(c, d, a)) or
            (o4 == 0 and _on_segment(c, d, b)))


def rect_inside_polygon(rect, poly):
    """True if the axis-aligned rectangle (x0, x1, y0, y1) lies entirely
    inside the simple polygon: all corners inside, no polygon vertex
    strictly inside the rectangle, and no boundary crossings. (Corner
    tests alone are not sufficient on this plate: a rectangle can
    straddle the tire cutout step with all four corners inside.)
    The test is strict: boundary contact — a corner or edge lying on
    the polygon boundary, including tangency — counts as outside.
    That conservatism is intended for seating patches."""
    x0, x1, y0, y1 = rect
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if not all(point_in_polygon(x, y, poly) for x, y in corners):
        return False
    if any(x0 < x < x1 and y0 < y < y1 for x, y in poly):
        return False
    edges = [(corners[i], corners[(i + 1) % 4]) for i in range(4)]
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        if any(segments_intersect(a, b, c, d) for c, d in edges):
            return False
    return True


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
    mount = build_mount()
    bpy.context.view_layer.update()

    # watertightness and connectivity of the unioned solid
    # (printable-shell requirement), and the seating patches extracted
    # from the finished mesh — not from the design parameters — so a
    # missing or raised foot cannot pass silently.
    bm = bmesh.new()
    bm.from_mesh(mount.data)
    nonmanifold = sum(1 for e in bm.edges if len(e.link_faces) != 2)
    volume_mm3 = bm.calc_volume() / (B["MM"] ** 3)
    bm.verts.ensure_lookup_table()
    seen, components = set(), 0
    for v in bm.verts:
        if v.index in seen:
            continue
        components += 1
        stack = [v]
        seen.add(v.index)
        while stack:
            cur = stack.pop()
            for e in cur.link_edges:
                o = e.other_vert(cur)
                if o.index not in seen:
                    seen.add(o.index)
                    stack.append(o)
    # Seating patches from the finished mesh: connected groups of
    # downward-facing coplanar bottom faces, with their real contact
    # area — vertex clusters alone could fake a patch from two
    # diagonally opposite corners touching the plane.
    bm.faces.ensure_lookup_table()
    # A candidate face counts only if EVERY vertex lies in the
    # seating plane: a centre+normal test would pass a tilted pad
    # whose centre happens to sit at the plane height.
    bottom_faces = [f for f in bm.faces
                    if abs(f.calc_center_median().z / B["MM"]
                           - PLATE_TOP_MM) < 1e-3 and f.normal.z < -0.99
                    and all(abs(v.co.z / B["MM"] - PLATE_TOP_MM) < 1e-3
                            for v in f.verts)]
    bottom_set = set(bottom_faces)
    patches, patch_areas = [], []
    seen_faces = set()
    for f0 in bottom_faces:
        if f0 in seen_faces:
            continue
        group, stack = [], [f0]
        seen_faces.add(f0)
        while stack:
            f = stack.pop()
            group.append(f)
            for e in f.edges:
                for nb in e.link_faces:
                    if nb in bottom_set and nb not in seen_faces:
                        seen_faces.add(nb)
                        stack.append(nb)
        pts = [(v.co.x / B["MM"], v.co.y / B["MM"])
               for f in group for v in f.verts]
        patches.append((min(p[0] for p in pts), max(p[0] for p in pts),
                        min(p[1] for p in pts), max(p[1] for p in pts)))
        patch_areas.append(sum(f.calc_area() for f in group)
                           / (B["MM"] ** 2))
    bm.free()

    outline = B["plate_outline"](B["PLATE_LENGTH_MM"], B["TIRE_DIAMETER_MM"])
    pts = B["world_verts"](mount)
    lo, hi = B["bounds"](pts)
    bottom = [(p.x, p.y) for p in pts if abs(p.z - PLATE_TOP_MM) < 1e-6]
    underside = [p for p in pts if abs(p.z - FRAME_BOTTOM_MM) < 0.01]
    frame_pts = [p for p in pts if p.z >= FRAME_BOTTOM_MM - 1e-6]
    feet_rects = [(FOOT_CENTRE_X_MM - FOOT_X_MM / 2,
                   FOOT_CENTRE_X_MM + FOOT_X_MM / 2,
                   side * FOOT_CENTRE_Y_MM - FOOT_Y_MM / 2,
                   side * FOOT_CENTRE_Y_MM + FOOT_Y_MM / 2)
                  for side in (+1, -1)]
    fit = {
        "mount_bottom_mm": round(lo[2], 3),
        "feet_on_plate_top_plane": abs(lo[2] - PLATE_TOP_MM) < 1e-6,
        "bottom_face_points_inside_plate":
            all(point_in_polygon(x, y, outline) for x, y in bottom),
        "design_footprint_inside_plate":
            all(rect_inside_polygon(r, outline) for r in feet_rects),
        "seating_patches_from_mesh": [
            {"bounds_mm": [round(v, 3) for v in r],
             "area_mm2": round(a, 1),
             "inside_plate": rect_inside_polygon(r, outline)}
            for r, a in zip(patches, patch_areas)],
        "both_feet_seated_from_mesh":
            len(patches) == 2 and
            all(rect_inside_polygon(r, outline) for r in patches) and
            all(any(all(abs(r[k] - d[k]) < 0.05 for k in range(4))
                    for d in feet_rects) for r in patches) and
            all(a >= 0.95 * FOOT_X_MM * FOOT_Y_MM for a in patch_areas),
        "feet_max_abs_y_mm":
            round(max(abs(y) for _, y in bottom), 3) if bottom else None,
        "frame_underside_mm":
            round(min(p.z for p in underside), 3) if underside else None,
        "frame_max_abs_y_mm":
            round(max(abs(p.y) for p in frame_pts), 3),
        "frame_top_mm": round(hi[2], 3),
        "clearances_mm": {},
    }
    for name, (x0, x1, y0, y1) in OBSTACLES.items():
        dx = max(x0 - hi[0], lo[0] - x1, 0.0)
        dy = max(y0 - hi[1], lo[1] - y1, 0.0)
        fit["clearances_mm"][name] = round((dx * dx + dy * dy) ** 0.5, 3) \
            if dx or dy else 0.0
    info = {"SensorMount": {
        "bounds_mm": {"min": [round(v, 3) for v in lo],
                      "max": [round(v, 3) for v in hi]},
        "volume_mm3": round(volume_mm3, 1),
        "nonmanifold_edges": nonmanifold,
        "connected_components": components,
    }}
    assert nonmanifold == 0, nonmanifold
    assert components == 1, components
    assert fit["both_feet_seated_from_mesh"], fit["seating_patches_from_mesh"]

    obj_path = os.path.join(out, "mount.obj")
    bpy.ops.wm.obj_export(filepath=obj_path, forward_axis="Y", up_axis="Z",
                          global_scale=1.0)
    parts = set()
    with open(obj_path) as f:
        for line in f:
            if line.startswith("o "):
                parts.add(line[2:].strip())
    assert parts == {"SensorMount"}, parts
    print(f"OBJ_CHECK: parts={sorted(parts)}")
    bpy.ops.export_mesh.stl(filepath=os.path.join(out, "mount.stl"),
                            axis_forward="Y", axis_up="Z", global_scale=1.0)
    render_mount(out, [mount])
    print("EXTRACTED_JSON: " + json.dumps(info))
    print("FIT_JSON: " + json.dumps(fit))


main()
