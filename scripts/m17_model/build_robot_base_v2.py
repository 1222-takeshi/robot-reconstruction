"""Variant model of the robot base with a refined rear plate outline (M17-10).

Variant of the maintained model script scripts/m17_model/build_robot_base.py
(v1, M17-04), which stays the maintained model; this v2 script changes ONLY
the base plate, from photo evidence in the frozen Capture A frames:

- the flat rear edge segment becomes a shallow circular arc (a crescent
  rear edge) whose apex is the measured rear point, so the plate length
  and end gaps are unchanged [estimated shape];
- one elongated slot per rear corner, long axis along X, cut through the
  plate [estimated];
- one small round hole per rear corner, rearward and outboard of the
  slot, cut through the plate [estimated].

Photo sources: Capture A frame 65 (rear-left view; close-up of one rear
corner tab shows the round hole and the slot) and frame 93 (rear-right
view; both rear corners and the curved rear edge). All other geometry,
the parameter values, the override interface and the outputs are
identical to v1. Ablation switches REAR_OUTLINE_MODE / REAR_FEATURES
near the parameter table exist only to attribute the comparison-loop
effect; their defaults are the full v2.

Regenerate the model by re-running this script; there is no
parametric-editing requirement beyond the override interface below.

Target: Blender 4.0.2, background mode, e.g.
  ~/rr185-run/run-blender.sh --background --python-exit-code 1 \
      --python scripts/m17_model/build_robot_base_v2.py -- --out-dir out
Overrides: --plate-length-mm, --tire-diameter-mm, --out-dir.

Frame: origin = midpoint of the axle centre line, +X = front (long plate
end), +Y = axle direction (robot's left), +Z = up.
Parameters are in mm; the Blender scene and the exports are in metres.

Outputs in --out-dir: model.stl, model.obj (separate `o` record per part)
plus its model.mtl sidecar, and view_iso.png, view_top.png, view_side.png. The script prints
EXTRACTED_JSON with the dimensions measured back from the built geometry.

Dimension provenance
--------------------
[measured]    Physical measurements recorded in M16-02
              (docs/m16-02-results/) and carried into the PoC handout v2
              (docs/m17-06-rubric-v2/handout-v2.md). The hub diameter is
              the outer diameter of the yellow hub disc (pinned definition,
              handout v2); it is not the centre boss. The plate is anchored
              by its top face: PLATE_TOP_ABOVE_AXLE_MM is the height of the
              plate top face above the axle centre line.
[derived]     Arithmetic consequence of measured values.
[provisional] Not measured. A placeholder that must be replaced by a
              measurement before any mating part or jig is designed
              against it (M13 rule: mating dimensions come from physical
              measurement, never from this model).
[estimated]   Estimated from the frozen photographs. Visual shape only;
              never used as a mating or critical dimension.
"""
import argparse
import json
import math
import os
import sys

import bmesh
import bpy
from mathutils import Euler, Vector

# ---------------- parameter table (mm, except counts) ----------------
# [measured] M16-02 physical measurements, via handout v2
TIRE_DIAMETER_MM = 67.2                # [measured] M12-01 D01
TIRE_WIDTH_MM = 24.6                   # [measured] M12-01 D02
OVERALL_WIDTH_MM = 151.8               # [measured] M12-01 D03
PLATE_WIDTH_MM = 99.3                  # [measured] M12-01 D05, at the tire cutouts
PLATE_LENGTH_MM = 206.3                # [measured] M12-02 E02
PLATE_END_TO_TIRE_REAR_MM = 44.3       # [measured] M12-02 E03
PLATE_END_TO_TIRE_FRONT_MM = 94.3      # [measured] M12-02 E04
HUB_FACE_SPACING_MM = 151.0            # [measured] M12-02 E08
HUB_DIAMETER_MM = 52.0                 # [measured] M12-02 E05; yellow disc outer
                                       # diameter (pinned definition), not the boss
PLATE_TOP_ABOVE_AXLE_MM = 13.2         # [measured] M16-02 plate-height measurement
                                       # (plate-height-measurement.json: 46.8 floor-to-top
                                       # minus 33.6 tire radius); plate anchored by top face

# [derived]
TIRE_CENTRE_SPACING_MM = 127.2         # [derived] overall width - tire width;
                                       # consistency-checked against the direct
                                       # reading 128.7 in M12-01 D08 (diff -1.5 mm)

# [provisional] not measured
PLATE_THICKNESS_MM = 3.0               # [provisional] plate thickness is not in
                                       # the M16-02 measurement set; placeholder

# [estimated] from the frozen photographs, visual only
PLATE_END_SECTION_WIDTH_MM = 110.0     # [estimated]
CUTOUT_X_CLEARANCE_MM = 4.0            # [estimated]
REAR_END_CORNER_X_MM = 22.0            # [estimated] rear arc depth
REAR_END_CORNER_Y_MM = 40.0            # [estimated] rear arc reach inboard
REAR_CRESCENT_DROP_MM = 3.0            # [estimated] v2: the rear corner arcs
                                       # start this far forward of the rear
                                       # apex and a circular arc (radius
                                       # (drop^2 + 15^2) / (2*drop) = 39.0)
                                       # closes the rear edge through the
                                       # apex; Capture A frames 65 / 93
REAR_SLOT_FORWARD_MM = 26.0            # [estimated] v2: rear slot centre,
                                       # forward of the rear apex; Capture A
                                       # frames 65 / 93 (one slot per corner)
REAR_SLOT_Y_MM = 36.0                  # [estimated] v2: rear slot centre |Y|
REAR_SLOT_LENGTH_MM = 18.0             # [estimated] v2: slot overall length (X)
REAR_SLOT_WIDTH_MM = 4.5               # [estimated] v2: slot width
REAR_HOLE_FORWARD_MM = 13.0            # [estimated] v2: rear hole centre,
                                       # forward of the rear apex; Capture A
                                       # frames 65 / 93 (one hole per corner).
                                       # Near the corner tip as photographed:
                                       # the hole centre is about 3.7 mm from
                                       # the outline and the minimum wall is
                                       # about 2.0 mm (slot: centre about
                                       # 17.9 mm, wall about 9.8 mm); both
                                       # walls are unchanged under the
                                       # scorer's perturbation overrides
REAR_HOLE_Y_MM = 42.0                  # [estimated] v2: rear hole centre |Y|
REAR_HOLE_DIAMETER_MM = 3.5            # [estimated] v2: rear hole diameter
REAR_OUTLINE_MODE = "crescent"         # ablation switch: "crescent" or "v1"
REAR_FEATURES = True                   # ablation switch: rear slots/holes
FRONT_CORNER_RADIUS_MM = 14.0          # [estimated]
TIRE_SHOULDER_CHAMFER_MM = 3.0         # [estimated]
HUB_RIM_RADIAL_MM = 3.5                # [estimated]
HUB_INNER_RECESS_MM = 2.0              # [estimated] disc back vs tire inner face
HUB_SPOKE_COUNT = 5                    # [estimated] counted in photos
HUB_SPOKE_WIDTH_MM = 8.0               # [estimated]
HUB_SPOKE_THICKNESS_MM = 4.0           # [estimated]
HUB_SPOKE_RECESS_MM = 1.0              # [estimated] spoke face behind rim face
HUB_BOSS_DIAMETER_MM = 14.0            # [estimated] centre boss, NOT the hub
AXLE_DIAMETER_MM = 5.4                 # [estimated]
AXLE_END_INSET_MM = 1.5                # [estimated] axle end behind hub face

SEGMENTS = 96                          # divisible by 4: exact circle bounding boxes
MM = 0.001


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out-dir", default="out")
    p.add_argument("--plate-length-mm", type=float, default=PLATE_LENGTH_MM)
    p.add_argument("--tire-diameter-mm", type=float, default=TIRE_DIAMETER_MM)
    return p.parse_args(argv)


# ---------------- geometry helpers (inputs in mm) ----------------
def material(name, rgb):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.diffuse_color = (*rgb, 1.0)
    return m


def add_prism(bm, pts, a0, a1, to_xyz, mat=0):
    """Extrude the 2D polygon pts between a0 and a1; to_xyz(u, v, a) -> xyz."""
    lo = [bm.verts.new(Vector(to_xyz(u, v, a0)) * MM) for u, v in pts]
    hi = [bm.verts.new(Vector(to_xyz(u, v, a1)) * MM) for u, v in pts]
    n = len(pts)
    faces = [bm.faces.new(lo), bm.faces.new(hi)]
    faces += [bm.faces.new((lo[i], lo[(i + 1) % n], hi[(i + 1) % n], hi[i]))
              for i in range(n)]
    for f in faces:
        f.material_index = mat


def add_revolved(bm, profile, mat=0):
    """Revolve a closed (radius, y) profile about the Y axis."""
    rings = []
    for i in range(SEGMENTS):
        t = 2 * math.pi * i / SEGMENTS
        rings.append([bm.verts.new(Vector((r * math.cos(t), y, r * math.sin(t))) * MM)
                      for r, y in profile])
    n = len(profile)
    for i in range(SEGMENTS):
        a, b = rings[i], rings[(i + 1) % SEGMENTS]
        for j in range(n):
            f = bm.faces.new((a[j], a[(j + 1) % n], b[(j + 1) % n], b[j]))
            f.material_index = mat


def circle(r):
    return [(r * math.cos(2 * math.pi * i / SEGMENTS),
             r * math.sin(2 * math.pi * i / SEGMENTS)) for i in range(SEGMENTS)]


def make_object(name, bm, mats, location=(0, 0, 0)):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    ob = bpy.data.objects.new(name, me)
    ob.location = Vector(location) * MM
    bpy.context.scene.collection.objects.link(ob)
    return ob


def rear_x(length, tire_d):
    """X of the plate's rear apex (the measured rear point)."""
    # Closure: length - (rear + tire + front) is split equally between both ends.
    # With the base values this is +0.5 mm, i.e. +0.25 mm at each end.
    residual = length - (PLATE_END_TO_TIRE_REAR_MM + tire_d + PLATE_END_TO_TIRE_FRONT_MM)
    return -(tire_d / 2 + PLATE_END_TO_TIRE_REAR_MM + residual / 2)


def plate_outline(length, tire_d):
    x_rear = rear_x(length, tire_d)
    x_front = tire_d / 2 + PLATE_END_TO_TIRE_FRONT_MM + \
        (length - (PLATE_END_TO_TIRE_REAR_MM + tire_d + PLATE_END_TO_TIRE_FRONT_MM)) / 2
    cut = tire_d / 2 + CUTOUT_X_CLEARANCE_MM
    w, n = PLATE_END_SECTION_WIDTH_MM / 2, PLATE_WIDTH_MM / 2
    rx, ry, r = REAR_END_CORNER_X_MM, REAR_END_CORNER_Y_MM, FRONT_CORNER_RADIUS_MM
    # v2: in crescent mode the rear corner arcs start REAR_CRESCENT_DROP_MM
    # forward of the apex, so their ellipse centres shift forward by the drop.
    drop = REAR_CRESCENT_DROP_MM if REAR_OUTLINE_MODE == "crescent" else 0.0
    co = rx + drop
    if x_rear + co >= -cut or x_front - r <= cut:
        raise ValueError("plate too short for the end sections around the tire cutouts")

    def arc(cx, cy, ax, ay, a0, a1, steps=16):
        return [(cx + ax * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
                 cy + ay * math.sin(math.radians(a0 + (a1 - a0) * i / steps)))
                for i in range(steps + 1)]

    # counter-clockwise, starting on the -Y side at the rear
    pts = arc(x_rear + co, -w + ry, rx, ry, 180, 270)
    pts += [(-cut, -w), (-cut, -n), (cut, -n), (cut, -w)]
    pts += arc(x_front - r, -w + r, r, r, 270, 360)
    pts += arc(x_front - r, w - r, r, r, 0, 90)
    pts += [(cut, w), (cut, n), (-cut, n), (-cut, w)]
    pts += arc(x_rear + co, w - ry, rx, ry, 90, 180)
    if drop > 0.0:
        # v2: close the rear edge with a circular arc through the two
        # corner-arc start points (x_rear + drop, +/- (w - ry)) and the
        # apex (x_rear, 0); centre (x_rear + C, 0), radius C. The arc's
        # first/last points duplicate the neighbouring outline points
        # and are dropped; short chords close the gaps.
        h = w - ry
        c = (drop * drop + h * h) / (2 * drop)
        a0 = math.degrees(math.atan2(h, drop - c))
        pts += arc(x_rear + c, 0.0, c, c, a0, 360.0 - a0, steps=12)[1:-1]
    return pts


def stadium(cx, cy, length, width):
    """Capsule polygon (long axis along X) centred at (cx, cy), CCW."""
    r = width / 2
    hl = length / 2 - r
    pts = [(cx + hl + r * math.cos(t), cy + r * math.sin(t))
           for t in [math.radians(-90 + 15 * i) for i in range(13)]]
    pts += [(cx - hl + r * math.cos(t), cy + r * math.sin(t))
            for t in [math.radians(90 + 15 * i) for i in range(13)]]
    return pts


def mesh_volume_mm3(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    v = bm.calc_volume()
    bm.free()
    return v / (MM ** 3)


def polygon_area(pts):
    return abs(sum(x1 * y2 - x2 * y1
                   for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))) / 2


def cut_rear_features(plate, length, tire_d, top):
    """Cut the v2 rear slots and holes through the plate [estimated].

    One elongated slot and one small round hole per rear corner, placed
    relative to the rear apex so the perturbation overrides keep them
    inside the outline. Boolean EXACT differences, applied one at a
    time; the volume removed by EACH cutter is checked against that
    cutter's tessellated polygon area times the plate thickness
    (+/-10%), so a single silently failed boolean cannot pass.
    """
    xr = rear_x(length, tire_d)
    z0, z1 = top - PLATE_THICKNESS_MM - 2.0, top + 2.0
    cutters = []
    for s in (+1, -1):
        cutters.append(stadium(xr + REAR_SLOT_FORWARD_MM, s * REAR_SLOT_Y_MM,
                               REAR_SLOT_LENGTH_MM, REAR_SLOT_WIDTH_MM))
        cutters.append([(xr + REAR_HOLE_FORWARD_MM + REAR_HOLE_DIAMETER_MM / 2
                         * math.cos(t),
                         s * REAR_HOLE_Y_MM + REAR_HOLE_DIAMETER_MM / 2
                         * math.sin(t))
                        for t in [2 * math.pi * i / 32 for i in range(32)]])
    for i, pts in enumerate(cutters):
        bm = bmesh.new()
        add_prism(bm, pts, z0, z1, lambda x, y, z: (x, y, z))
        cutter = make_object("RearCutter%d" % i, bm, [])
        mod_name = "cut%d" % i
        try:
            mod = plate.modifiers.new(name=mod_name, type="BOOLEAN")
            mod.operation = "DIFFERENCE"
            mod.solver = "EXACT"
            mod.object = cutter
            bpy.context.view_layer.objects.active = plate
            plate.select_set(True)
            before = mesh_volume_mm3(plate)
            result = bpy.ops.object.modifier_apply(modifier=mod_name)
            if result != {"FINISHED"}:
                raise RuntimeError("boolean apply for cutter %d returned "
                                   "%r" % (i, result))
            removed = before - mesh_volume_mm3(plate)
            expected = polygon_area(pts) * PLATE_THICKNESS_MM
            if not (0.9 * expected < removed < 1.1 * expected):
                raise RuntimeError("cutter %d removed %.1f mm^3, expected "
                                   "%.1f mm^3" % (i, removed, expected))
        finally:
            plate.select_set(False)
            try:
                leftover = plate.modifiers[mod_name]
            except (KeyError, ReferenceError):
                leftover = None  # a successful apply consumes the modifier
            if leftover is not None:
                plate.modifiers.remove(leftover)
            mesh = cutter.data
            bpy.data.objects.remove(cutter, do_unlink=True)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)


def build_plate(length, tire_d):
    bm = bmesh.new()
    top = PLATE_TOP_ABOVE_AXLE_MM  # anchored by the TOP face
    add_prism(bm, plate_outline(length, tire_d), top - PLATE_THICKNESS_MM, top,
              lambda x, y, z: (x, y, z))
    plate = make_object("BasePlate", bm, [material("Plate_Tan", (0.55, 0.33, 0.12))])
    if REAR_FEATURES:
        cut_rear_features(plate, length, tire_d, top)
    return plate


def build_tire(name, side, tire_d):
    """side = +1 (left, +Y) or -1 (right). Object origin = tire centre."""
    R, hw = tire_d / 2, TIRE_WIDTH_MM / 2
    hr = HUB_DIAMETER_MM / 2
    c = TIRE_SHOULDER_CHAMFER_MM
    if R - c <= hr:
        raise ValueError("tire diameter too small for the independent hub diameter")
    # local axial coordinate a, positive = outward
    face = HUB_FACE_SPACING_MM / 2 - TIRE_CENTRE_SPACING_MM / 2
    back = -hw + HUB_INNER_RECESS_MM
    spoke_face = face - HUB_SPOKE_RECESS_MM
    rim_in = hr - HUB_RIM_RADIAL_MM
    boss_r = HUB_BOSS_DIAMETER_MM / 2

    bm = bmesh.new()
    add_revolved(bm, [(r, side * a) for r, a in (
        (hr, -hw), (R - c, -hw), (R, -hw + c), (R, hw - c), (R - c, hw), (hr, hw))], 0)
    add_revolved(bm, [(r, side * a) for r, a in (
        (rim_in, back), (hr, back), (hr, face), (rim_in, face))], 1)
    # centre boss, flush with (never beyond) the disc outer face
    add_prism(bm, circle(boss_r), side * back, side * face,
              lambda x, z, a: (x, a, z), 1)
    s = HUB_SPOKE_WIDTH_MM / 2
    for k in range(HUB_SPOKE_COUNT):
        t = math.pi / 2 + 2 * math.pi * k / HUB_SPOKE_COUNT
        ct, st = math.cos(t), math.sin(t)
        pts = [(r * ct - v * st, r * st + v * ct) for r, v in
               ((boss_r - 1, -s), (rim_in + 0.5, -s), (rim_in + 0.5, s), (boss_r - 1, s))]
        add_prism(bm, pts, side * (spoke_face - HUB_SPOKE_THICKNESS_MM), side * spoke_face,
                  lambda x, z, a: (x, a, z), 1)
    return make_object(name, bm,
                       [material("Tire_Black", (0.015, 0.015, 0.015)),
                        material("Hub_Yellow", (0.9, 0.6, 0.0))],
                       (0, side * TIRE_CENTRE_SPACING_MM / 2, 0))


def build_axle():
    bm = bmesh.new()
    half = HUB_FACE_SPACING_MM / 2 - AXLE_END_INSET_MM
    add_prism(bm, circle(AXLE_DIAMETER_MM / 2), -half, half, lambda x, z, y: (x, y, z))
    return make_object("Axle", bm, [material("Axle_Grey", (0.4, 0.4, 0.42))])


# ---------------- measurement from built geometry ----------------
def world_verts(ob):
    return [(ob.matrix_world @ v.co) / MM for v in ob.data.vertices]


def bounds(pts):
    return ([min(p[i] for p in pts) for i in range(3)],
            [max(p[i] for p in pts) for i in range(3)])


def centre(ob):
    lo, hi = bounds(world_verts(ob))
    return [(a + b) / 2 for a, b in zip(lo, hi)]


def hub_verts(ob):
    idx = set()
    for f in ob.data.polygons:
        if ob.data.materials[f.material_index].name == "Hub_Yellow":
            idx.update(f.vertices)
    pts = world_verts(ob)
    return [pts[i] for i in idx]


def width_at_x(ob, x):
    """Y extent of the mesh cross-section on the plane X = x (mm)."""
    pts = world_verts(ob)
    ys = []
    for e in ob.data.edges:
        a, b = (pts[i] for i in e.vertices)
        if a.x == b.x:
            if a.x == x:
                ys.extend((a.y, b.y))
        elif (a.x - x) * (b.x - x) <= 0:
            ys.append(a.y + (b.y - a.y) * (x - a.x) / (b.x - a.x))
    return max(ys) - min(ys)


def extract(plate, left, right, axle):
    bpy.context.view_layer.update()
    plo, phi = bounds(world_verts(plate))
    tlo, thi = bounds(world_verts(left))
    rlo, rhi = bounds(world_verts(right))
    cl, cr, ca = centre(left), centre(right), centre(axle)
    hl, hr = hub_verts(left), hub_verts(right)
    hub_d = 2 * sum(max(math.hypot(p.x - c[0], p.z - c[2]) for p in h)
                    for h, c in ((hl, cl), (hr, cr))) / 2
    values = {
        "tire_diameter_mm": thi[0] - tlo[0],
        "tire_width_mm": thi[1] - tlo[1],
        "overall_width_mm": max(thi[1], rhi[1]) - min(tlo[1], rlo[1]),
        "plate_width_mm": width_at_x(plate, ca[0]),
        "plate_length_mm": phi[0] - plo[0],
        "plate_end_to_tire_rear_mm": min(tlo[0], rlo[0]) - plo[0],
        "plate_end_to_tire_front_mm": phi[0] - max(thi[0], rhi[0]),
        "hub_face_spacing_mm": max(p.y for p in hl) - min(p.y for p in hr),
        "hub_diameter_mm": hub_d,
        "plate_top_above_axle_mm": phi[2] - ca[2],
        "tire_centre_spacing_mm": abs(cl[1] - cr[1]),
    }
    return {k: round(v, 3) for k, v in values.items()}


# ---------------- export and render ----------------
def verify_obj(path):
    parts, cur = {}, None
    with open(path) as f:
        for line in f:
            if line.startswith("o "):
                cur = line[2:].strip()
                parts[cur] = []
            elif line.startswith("v "):
                parts[cur].append([float(s) for s in line.split()[1:4]])
    assert set(parts) == {"BasePlate", "Tire_Left", "Tire_Right", "Axle"}, set(parts)
    ys = [v[1] for p in parts.values() for v in p]
    l, r = (bounds(parts[n]) for n in ("Tire_Left", "Tire_Right"))
    cl = [(a + b) / 2 for a, b in zip(*l)]
    cr = [(a + b) / 2 for a, b in zip(*r)]
    assert abs(cl[0] - cr[0]) < 1e-5 and abs(cl[2] - cr[2]) < 1e-5 and cl[1] > cr[1]
    span = max(ys) - min(ys)
    assert abs(span - OVERALL_WIDTH_MM * MM) < 1e-4, span
    print(f"OBJ_CHECK: parts={sorted(parts)} y_span_m={span:.6f} "
          f"tire_centres_m={cl} {cr}")


def render(out_dir, objects):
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
    for name, direction in (("view_iso", (1, -1, 0.7)), ("view_top", (0, 0, 1)),
                            ("view_side", (0, -1, 0))):
        d = Vector(direction).normalized()
        # top view is set explicitly so that +X (front) points right
        q = Euler((0, 0, 0)).to_quaternion() if name == "view_top" else d.to_track_quat("Z", "Y")
        cam.location = d * 1.0
        cam.rotation_euler = q.to_euler()
        local = [q.inverted() @ p for p in pts]
        # camera looks at the origin, so frame symmetrically about it
        cam_data.ortho_scale = 2.15 * max(
            max(abs(p.x) for p in local), max(abs(p.y) for p in local) * 640 / 480)
        scene.render.filepath = os.path.join(out_dir, name + ".png")
        bpy.ops.render.render(write_still=True)


def main():
    args = parse_args()
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    assert abs(OVERALL_WIDTH_MM - TIRE_WIDTH_MM - TIRE_CENTRE_SPACING_MM) < 1e-6

    bpy.ops.wm.read_factory_settings(use_empty=True)
    plate = build_plate(args.plate_length_mm, args.tire_diameter_mm)
    left = build_tire("Tire_Left", +1, args.tire_diameter_mm)
    right = build_tire("Tire_Right", -1, args.tire_diameter_mm)
    axle = build_axle()
    objects = (plate, left, right, axle)
    bpy.context.view_layer.update()

    obj_path = os.path.join(out, "model.obj")
    bpy.ops.wm.obj_export(filepath=obj_path, forward_axis="Y", up_axis="Z",
                          global_scale=1.0)
    verify_obj(obj_path)
    bpy.ops.wm.stl_export(filepath=os.path.join(out, "model.stl"),
                            forward_axis="Y", up_axis="Z", global_scale=1.0)  # metres
    render(out, objects)
    print("EXTRACTED_JSON: " + json.dumps(extract(*objects)))


main()
