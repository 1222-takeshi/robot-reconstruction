"""Robot base with plate-top equipment — spatial-context model (M17-05).

Extension of the maintained base model (scripts/m17_model/build_robot_base.py,
Issue #187): adds the equipment that sits on and under the base plate —
control board, battery box, connector block, motors/gearboxes and caster —
as separate named objects, plus the base parts unchanged.

The base script is reused as a library: it is loaded with its trailing
entry-point call removed (the loader validates that the file really ends
with that call and refuses anything else), so its builders and parameter
table are used byte-for-byte and the base file itself is not modified
(its scorer gate is unaffected). This file only adds equipment geometry,
fit and interference checks and its own exports.

Target: Blender 4.0.2, background mode, e.g.
  ~/rr185-run/run-blender.sh --background --python-exit-code 1 \
      --python scripts/m17_model/build_robot_top.py -- --out-dir out
Overrides: --out-dir.

Frame and units: as the base model (origin = midpoint of the axle centre
line, +X = front, +Y = axle direction / robot's left, +Z = up; mm in the
parameter table, metres in the scene and the exports).

Dimension provenance
--------------------
Base parts: as documented in build_robot_base.py ([measured] values from
M16-02, plate anchored by its top face at 13.2 mm above the axle centre).

Equipment (this file): every equipment dimension and position is
[estimated] from the frozen photographs (IMG_2382 / IMG_2384, recorded in
docs/m16-02-results/README.md: Pico board, orange connector and a battery
box strapped across the axle line on the plate top; the M12/M16 records
name motors, gearboxes and a caster without dimensions). No equipment
dimension is a measured value, and none may be used as a mating or
critical dimension. Positions are anchored to references whose own
provenance is: the plate top plane (+13.2 mm, [measured]), the axle
line (frame origin) and the plate outline (measured length / narrow
width, with [estimated] end sections and corner geometry, as tagged in
the base model). Two interfaces inherit earlier tags and are flagged
where used:
  - the plate bottom plane (+10.2 mm) depends on the plate thickness,
    which is [provisional] in the base model (3.0 mm placeholder);
  - the floor plane (-33.6 mm) is [derived] from the measured tire
    diameter (axle centre one tire radius above the floor).

Multi-part equipment items (battery box + strap, board slab +
components, caster bracket + ball) are boolean-unioned into single
solids, so the exported meshes carry no internal overlap volumes.
The motor/gearbox blocks are envelopes: the axle passes through them
(the shaft enters the gearbox on the real robot), so the axle-motor
penetration is intentional and is whitelisted, with that reason, in
the interference check printed by this script.

Outputs in --out-dir: model_top.stl, model_top.obj (separate `o` record
per part) plus its model_top.mtl sidecar, and view_iso.png /
view_top.png / view_side.png of the full robot. The script prints
EQUIPMENT_JSON (per-part bounds and provenance), FIT_JSON (interface
checks measured back from the built geometry) and INTERFERENCE_JSON
(pairwise overlap check; only the whitelisted coaxial penetrations
may appear).
"""
import argparse
import json
import os
import sys

import bmesh
import bpy
from mathutils import Vector


def load_base():
    """Load build_robot_base.py as a library (entry-point call removed).

    The gated base script ends with a bare top-level ``main()`` call.
    Refuse to load anything whose last non-empty line is not exactly
    that call, so a reformatted base can never run silently at import.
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
PLATE_TOP_MM = B["PLATE_TOP_ABOVE_AXLE_MM"]            # [measured] +13.2
PLATE_BOTTOM_MM = PLATE_TOP_MM - B["PLATE_THICKNESS_MM"]  # [provisional] +10.2
FLOOR_MM = -B["TIRE_DIAMETER_MM"] / 2                  # [derived] -33.6
TIRE_INNER_FACE_MM = B["TIRE_CENTRE_SPACING_MM"] / 2 - B["TIRE_WIDTH_MM"] / 2
# [derived] 51.3: inner face of each tire from the measured spacing/width

# ---------------- equipment parameter table (mm) ----------------
# EVERY value in this table is [estimated] from the frozen photographs.
# Visual / spatial context only; never a mating or critical dimension.
BATTERY_BOX_X_MM = 56.0        # [estimated] centred on the axle line (x = 0),
BATTERY_BOX_Y_MM = 92.0        # [estimated] strapped across the axle line
BATTERY_BOX_H_MM = 26.0        # [estimated] height above the plate top
BATTERY_STRAP_X_MM = 10.0      # [estimated] tape strap band across the box
STRAP_PROUD_MM = 0.5           # [estimated] strap shell stands proud of the box
STRAP_EMBED_MM = 1.0           # [estimated] strap shell embeds into the box
BOARD_COMPONENT_EMBED_MM = 0.5  # [estimated] component block embeds into the slab
BOARD_X_MM = 51.0              # [estimated] Pico-class board, long axis along X
BOARD_Y_MM = 21.0              # [estimated]
BOARD_THICKNESS_MM = 1.6       # [estimated] board slab
BOARD_COMPONENT_H_MM = 3.5     # [estimated] component block above the slab
BOARD_COMPONENT_X0_MM = -20.0  # [estimated] component block along the board's
BOARD_COMPONENT_X1_MM = 15.0   # [estimated] long axis (X), relative to centre
BOARD_COMPONENT_Y_MM = 15.0    # [estimated] component block width across the board
# Placement corrected under Issue #210 (2026-12-10): Capture A frames
# 65 / 93 / 120 place the board and the connector on the FRONT (long)
# plate section, on the opposite side of the battery box from the
# slotted rear tabs; the original M17-05 placement put them on the
# rear section. See docs/m17-11-results/README.md.
BOARD_CENTRE_X_MM = 86.0       # [estimated] front section of the plate top,
BOARD_CENTRE_Y_MM = -8.0       # [estimated] clear of the battery box in X
CONNECTOR_X_MM = 14.0          # [estimated] orange connector block, by the board
CONNECTOR_Y_MM = 12.0          # [estimated]
CONNECTOR_H_MM = 9.0           # [estimated]
CONNECTOR_CENTRE_X_MM = 45.0   # [estimated] front section, between the
                               # battery box and the board (Issue #210)
CONNECTOR_CENTRE_Y_MM = 32.0   # [estimated]
MOTOR_X_MM = 32.0              # [estimated] gearbox block under the plate,
MOTOR_Y_MM = 22.0              # [estimated] inboard of each tire, at the axle
MOTOR_CENTRE_Y_MM = 38.0       # [estimated]
MOTOR_BOTTOM_MM = -14.0        # [estimated] block bottom (top = plate bottom)
CASTER_CENTRE_X_MM = 95.0      # [estimated] under the front plate section
CASTER_BRACKET_X_MM = 16.0     # [estimated]
CASTER_BRACKET_Y_MM = 16.0     # [estimated]
CASTER_BRACKET_BOTTOM_MM = -16.0  # [estimated] (top = plate bottom; the
                               # bracket embeds into the ball, see below)
CASTER_BALL_R_MM = 10.0        # [estimated] ball resting on the floor plane

EQUIPMENT_PROVENANCE = "estimated"


# ---------------- geometry helpers (inputs in mm) ----------------
def box(bm, x0, x1, y0, y1, z0, z1, mat=0):
    B["add_prism"](bm, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], z0, z1,
                   lambda x, y, z: (x, y, z), mat)


def box_object(name, x0, x1, y0, y1, z0, z1, mat):
    bm = bmesh.new()
    box(bm, x0, x1, y0, y1, z0, z1)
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


def finish(ob, provenance_note):
    ob["provenance"] = EQUIPMENT_PROVENANCE
    ob["provenance_note"] = provenance_note
    return ob


def reassign_material(ob, mat_index, predicate):
    """Set material_index on polygons whose centre (mm) matches predicate."""
    for f in ob.data.polygons:
        c = f.center / B["MM"]
        if predicate(c.x, c.y, c.z):
            f.material_index = mat_index


def build_battery_box():
    mat_body = B["material"]("Battery_Black", (0.02, 0.02, 0.02))
    mat_strap = B["material"]("Strap_Dark", (0.05, 0.05, 0.06))
    hx, hy = BATTERY_BOX_X_MM / 2, BATTERY_BOX_Y_MM / 2
    top = PLATE_TOP_MM + BATTERY_BOX_H_MM
    body = box_object("BatteryBox", -hx, hx, -hy, hy, PLATE_TOP_MM, top, mat_body)
    body.data.materials.append(mat_strap)
    s, p, e = BATTERY_STRAP_X_MM / 2, STRAP_PROUD_MM, STRAP_EMBED_MM
    # The strap is a single channel-profile prism (an inverted U in the
    # Y-Z plane) extruded along X and unioned with the body: one piece,
    # no panel junctions, no sliver edges. Its walls embed STRAP_EMBED_MM
    # into the body and stand STRAP_PROUD_MM proud of it.
    yo, yi = hy + p, hy - e
    zo, zi = top + p, top - e
    profile = [(-yo, PLATE_TOP_MM), (-yo, zo), (yo, zo), (yo, PLATE_TOP_MM),
               (yi, PLATE_TOP_MM), (yi, zi), (-yi, zi), (-yi, PLATE_TOP_MM)]
    bm = bmesh.new()
    B["add_prism"](bm, profile, -s, s, lambda y, z, x: (x, y, z))
    strap = B["make_object"]("_strap", bm, [mat_strap])
    union_into(body, strap)
    reassign_material(body, 1, lambda x, y, z: abs(x) <= s + 0.01 and
                      (abs(y) >= yi - 0.01 or z >= zi - 0.01))
    return finish(body, "box + tape strap across the axle line "
                        "(M16-02 photo note); strap unioned as one "
                        "channel-profile shell")


def build_control_board():
    mat_board = B["material"]("Board_Green", (0.0, 0.25, 0.08))
    mat_comp = B["material"]("Component_Black", (0.03, 0.03, 0.03))
    cx, cy = BOARD_CENTRE_X_MM, BOARD_CENTRE_Y_MM
    slab_top = PLATE_TOP_MM + BOARD_THICKNESS_MM
    board = box_object("ControlBoard", cx - BOARD_X_MM / 2, cx + BOARD_X_MM / 2,
                       cy - BOARD_Y_MM / 2, cy + BOARD_Y_MM / 2,
                       PLATE_TOP_MM, slab_top, mat_board)
    board.data.materials.append(mat_comp)
    x0, x1 = cx + BOARD_COMPONENT_X0_MM, cx + BOARD_COMPONENT_X1_MM
    y0, y1 = cy - BOARD_COMPONENT_Y_MM / 2, cy + BOARD_COMPONENT_Y_MM / 2
    comp = box_object("_comp", x0, x1, y0, y1,
                      slab_top - BOARD_COMPONENT_EMBED_MM,
                      slab_top + BOARD_COMPONENT_H_MM, mat_comp)
    union_into(board, comp)
    # Component faces only: cap and walls sit strictly above the slab
    # top. (A z >= slab_top test would also catch the exposed slab-top
    # face, whose centroid falls inside the component footprint.)
    reassign_material(board, 1, lambda x, y, z: z > slab_top + 0.01 and
                      x0 - 0.01 <= x <= x1 + 0.01 and
                      y0 - 0.01 <= y <= y1 + 0.01)
    return finish(board, "Pico-class board on the plate top "
                         "(M16-02 photo note); components unioned with the slab")


def build_connector_block():
    cx, cy = CONNECTOR_CENTRE_X_MM, CONNECTOR_CENTRE_Y_MM
    ob = box_object("ConnectorBlock", cx - CONNECTOR_X_MM / 2,
                    cx + CONNECTOR_X_MM / 2, cy - CONNECTOR_Y_MM / 2,
                    cy + CONNECTOR_Y_MM / 2,
                    PLATE_TOP_MM, PLATE_TOP_MM + CONNECTOR_H_MM,
                    B["material"]("Connector_Orange", (0.9, 0.35, 0.02)))
    return finish(ob, "orange connector block by the board (M16-02 photo note)")


def build_motor(name, side):
    cy = side * MOTOR_CENTRE_Y_MM
    ob = box_object(name, -MOTOR_X_MM / 2, MOTOR_X_MM / 2,
                    cy - MOTOR_Y_MM / 2, cy + MOTOR_Y_MM / 2,
                    MOTOR_BOTTOM_MM, PLATE_BOTTOM_MM,
                    B["material"]("Motor_Grey", (0.25, 0.25, 0.27)))
    return finish(ob, "motor/gearbox envelope under the plate at the axle "
                      "line; the axle passes through it (shaft penetration, "
                      "whitelisted in the interference check); top face uses "
                      "the [provisional] plate bottom plane")


def build_caster():
    mat = B["material"]("Caster_Grey", (0.3, 0.3, 0.32))
    cx = CASTER_CENTRE_X_MM
    bracket = box_object("Caster", cx - CASTER_BRACKET_X_MM / 2,
                         cx + CASTER_BRACKET_X_MM / 2,
                         -CASTER_BRACKET_Y_MM / 2, CASTER_BRACKET_Y_MM / 2,
                         CASTER_BRACKET_BOTTOM_MM, PLATE_BOTTOM_MM, mat)
    bm = bmesh.new()
    out = bmesh.ops.create_uvsphere(
        bm, u_segments=24, v_segments=16, radius=CASTER_BALL_R_MM * B["MM"])
    centre = Vector((cx, 0.0, FLOOR_MM + CASTER_BALL_R_MM)) * B["MM"]
    for v in out["verts"]:
        v.co += centre
    ball = B["make_object"]("_ball", bm, [mat])
    union_into(bracket, ball)
    return finish(bracket, "caster under the front plate section; bracket "
                           "embeds into the ball as its housing and is unioned "
                           "with it; ball bottom on the [derived] floor "
                           "plane; bracket top uses the [provisional] "
                           "plate bottom plane")


# ---------------- containment and interference checks ----------------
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


def aabb(ob):
    return B["bounds"](B["world_verts"](ob))


def overlap_volume(a, b):
    (alo, ahi), (blo, bhi) = a, b
    v = 1.0
    for i in range(3):
        v *= max(0.0, min(ahi[i], bhi[i]) - max(alo[i], blo[i]))
    return v


# Pairs whose overlap is intentional and documented: the axle is coaxial
# with the tires (base model) and passes through the gearbox envelopes.
INTERFERENCE_WHITELIST = {
    frozenset(("Axle", "Tire_Left")), frozenset(("Axle", "Tire_Right")),
    frozenset(("Axle", "Motor_Left")), frozenset(("Axle", "Motor_Right")),
}


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out-dir", default="out")
    args = p.parse_args(argv)
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    plate = B["build_plate"](B["PLATE_LENGTH_MM"], B["TIRE_DIAMETER_MM"])
    left = B["build_tire"]("Tire_Left", +1, B["TIRE_DIAMETER_MM"])
    right = B["build_tire"]("Tire_Right", -1, B["TIRE_DIAMETER_MM"])
    axle = B["build_axle"]()
    equipment = [build_battery_box(), build_control_board(),
                 build_connector_block(), build_motor("Motor_Left", +1),
                 build_motor("Motor_Right", -1), build_caster()]
    objects = [plate, left, right, axle] + equipment
    bpy.context.view_layer.update()

    outline = B["plate_outline"](B["PLATE_LENGTH_MM"], B["TIRE_DIAMETER_MM"])
    boxes = {ob.name: aabb(ob) for ob in objects}
    info, fit = {}, {}
    for ob in equipment:
        lo, hi = boxes[ob.name]
        info[ob.name] = {
            "provenance": EQUIPMENT_PROVENANCE,
            "bounds_mm": {"min": [round(v, 3) for v in lo],
                          "max": [round(v, 3) for v in hi]},
        }
    for name in ("BatteryBox", "ControlBoard", "ConnectorBlock"):
        lo, hi = boxes[name]
        fit[name] = {
            "bottom_on_plate_top_mm": round(lo[2], 3),
            "bottom_on_plate_top_ok": abs(lo[2] - PLATE_TOP_MM) < 1e-6,
            "footprint_inside_plate":
                rect_inside_polygon((lo[0], hi[0], lo[1], hi[1]), outline),
        }
    for name in ("Motor_Left", "Motor_Right"):
        lo, hi = boxes[name]
        fit[name] = {
            "top_on_plate_bottom_mm": round(hi[2], 3),
            "top_on_plate_bottom_ok": abs(hi[2] - PLATE_BOTTOM_MM) < 1e-6,
            "mounting_face_inside_plate":
                rect_inside_polygon((lo[0], hi[0], lo[1], hi[1]), outline),
            "clear_of_tire_inner_face_mm":
                round(TIRE_INNER_FACE_MM - max(abs(lo[1]), abs(hi[1])), 3),
        }
    lo, hi = boxes["Caster"]
    cx = CASTER_CENTRE_X_MM
    fit["Caster"] = {
        "bottom_on_floor_mm": round(lo[2], 3),
        "bottom_on_floor_ok": abs(lo[2] - FLOOR_MM) < 1e-3,
        "top_on_plate_bottom_ok": abs(hi[2] - PLATE_BOTTOM_MM) < 1e-6,
        "bracket_footprint_inside_plate": rect_inside_polygon(
            (cx - CASTER_BRACKET_X_MM / 2, cx + CASTER_BRACKET_X_MM / 2,
             -CASTER_BRACKET_Y_MM / 2, CASTER_BRACKET_Y_MM / 2), outline),
    }
    # AABB overlap screen over every pair that involves an equipment
    # object (conservative: an AABB overlap is reported, then judged).
    # Base-internal pairs are covered by the repo scorer's BVH check,
    # and an AABB test there would false-positive on the round tires
    # against the plate outline box.
    interference = []
    names = [ob.name for ob in objects]
    equipment_names = {ob.name for ob in equipment}
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            if names[i] not in equipment_names and \
                    names[j] not in equipment_names:
                continue
            v = overlap_volume(boxes[names[i]], boxes[names[j]])
            if v > 1e-6:
                interference.append({
                    "pair": [names[i], names[j]],
                    "aabb_overlap_mm3": round(v, 3),
                    "whitelisted":
                        frozenset((names[i], names[j])) in INTERFERENCE_WHITELIST,
                })
    unexpected = [e for e in interference if not e["whitelisted"]]
    assert not unexpected, unexpected

    obj_path = os.path.join(out, "model_top.obj")
    bpy.ops.wm.obj_export(filepath=obj_path, forward_axis="Y", up_axis="Z",
                          global_scale=1.0)
    parts = set()
    with open(obj_path) as f:
        for line in f:
            if line.startswith("o "):
                parts.add(line[2:].strip())
    expected = {"BasePlate", "Tire_Left", "Tire_Right", "Axle",
                "BatteryBox", "ControlBoard", "ConnectorBlock",
                "Motor_Left", "Motor_Right", "Caster"}
    assert parts == expected, parts
    print(f"OBJ_CHECK: parts={sorted(parts)}")
    bpy.ops.export_mesh.stl(filepath=os.path.join(out, "model_top.stl"),
                            axis_forward="Y", axis_up="Z", global_scale=1.0)
    B["render"](out, objects)
    print("EQUIPMENT_JSON: " + json.dumps(info))
    print("FIT_JSON: " + json.dumps(fit))
    print("INTERFERENCE_JSON: " + json.dumps(interference))


main()
