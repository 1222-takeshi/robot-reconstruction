"""Robot base with plate-top equipment — spatial-context model (M17-05).

Extension of the maintained base model (scripts/m17_model/build_robot_base.py,
Issue #187): adds the equipment that sits on and under the base plate —
control board, battery box, connector block, motors/gearboxes and caster —
as separate named objects, plus the base parts unchanged.

The base script is reused as a library: it is loaded with its trailing
entry-point call removed, so its builders and parameter table are used
byte-for-byte and the base file itself is not modified (its scorer gate
is unaffected). This file only adds equipment geometry, fit checks and
its own exports.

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
critical dimension. Positions are anchored to measured references only:
the plate outline, the plate top plane (+13.2 mm) and the axle line.
Two interfaces inherit earlier tags and are flagged where used:
  - the plate bottom plane (+10.2 mm) depends on the plate thickness,
    which is [provisional] in the base model (3.0 mm placeholder);
  - the floor plane (-33.6 mm) is [derived] from the measured tire
    diameter (axle centre one tire radius above the floor).

Outputs in --out-dir: model_top.stl, model_top.obj (separate `o` record
per part) plus its model_top.mtl sidecar, and view_iso.png /
view_top.png / view_side.png of the full robot. The script prints
EQUIPMENT_JSON (per-part bounds and provenance) and FIT_JSON (interface
checks measured back from the built geometry).
"""
import argparse
import json
import os
import sys

import bmesh
import bpy
from mathutils import Vector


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
PLATE_TOP_MM = B["PLATE_TOP_ABOVE_AXLE_MM"]            # [measured] +13.2
PLATE_BOTTOM_MM = PLATE_TOP_MM - B["PLATE_THICKNESS_MM"]  # [provisional] +10.2
FLOOR_MM = -B["TIRE_DIAMETER_MM"] / 2                  # [derived] -33.6
TIRE_INNER_FACE_MM = B["TIRE_CENTRE_SPACING_MM"] / 2 - B["TIRE_WIDTH_MM"] / 2  # 51.3

# ---------------- equipment parameter table (mm) ----------------
# EVERY value in this table is [estimated] from the frozen photographs.
# Visual / spatial context only; never a mating or critical dimension.
BATTERY_BOX_X_MM = 56.0        # [estimated] centred on the axle line (x = 0),
BATTERY_BOX_Y_MM = 92.0        # [estimated] strapped across the axle line
BATTERY_BOX_H_MM = 26.0        # [estimated] height above the plate top
BATTERY_STRAP_X_MM = 10.0      # [estimated] tape strap band across the box
BOARD_LENGTH_MM = 51.0         # [estimated] Pico-class board, long axis along X
BOARD_WIDTH_MM = 21.0          # [estimated]
BOARD_THICKNESS_MM = 1.6       # [estimated] board slab
BOARD_COMPONENT_H_MM = 3.5     # [estimated] component block above the slab
BOARD_CENTRE_X_MM = -45.0      # [estimated] rear section of the plate top
BOARD_CENTRE_Y_MM = -15.0      # [estimated]
CONNECTOR_X_MM = 14.0          # [estimated] orange connector block, by the board
CONNECTOR_Y_MM = 12.0          # [estimated]
CONNECTOR_H_MM = 9.0           # [estimated]
CONNECTOR_CENTRE_X_MM = -45.0  # [estimated]
CONNECTOR_CENTRE_Y_MM = 8.0    # [estimated]
MOTOR_X_MM = 32.0              # [estimated] gearbox block under the plate,
MOTOR_Y_MM = 22.0              # [estimated] inboard of each tire, at the axle
MOTOR_CENTRE_Y_MM = 38.0       # [estimated]
MOTOR_BOTTOM_MM = -14.0        # [estimated] block bottom (top = plate bottom)
CASTER_CENTRE_X_MM = 95.0      # [estimated] under the front plate section
CASTER_BRACKET_X_MM = 16.0     # [estimated]
CASTER_BRACKET_Y_MM = 16.0     # [estimated]
CASTER_BRACKET_BOTTOM_MM = -14.0  # [estimated] (top = plate bottom)
CASTER_BALL_R_MM = 10.0        # [estimated] ball resting on the floor plane

EQUIPMENT_PROVENANCE = "estimated"


# ---------------- geometry helpers (inputs in mm) ----------------
def box(bm, x0, x1, y0, y1, z0, z1, mat=0):
    B["add_prism"](bm, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], z0, z1,
                   lambda x, y, z: (x, y, z), mat)


def finish(name, bm, mats, provenance_note):
    ob = B["make_object"](name, bm, mats)
    ob["provenance"] = EQUIPMENT_PROVENANCE
    ob["provenance_note"] = provenance_note
    return ob


def build_battery_box():
    bm = bmesh.new()
    hx, hy = BATTERY_BOX_X_MM / 2, BATTERY_BOX_Y_MM / 2
    box(bm, -hx, hx, -hy, hy, PLATE_TOP_MM, PLATE_TOP_MM + BATTERY_BOX_H_MM, 0)
    s = BATTERY_STRAP_X_MM / 2  # strap band, slightly proud of the box
    box(bm, -s, s, -hy - 0.5, hy + 0.5, PLATE_TOP_MM,
        PLATE_TOP_MM + BATTERY_BOX_H_MM + 0.5, 1)
    return finish("BatteryBox", bm,
                  [B["material"]("Battery_Black", (0.02, 0.02, 0.02)),
                   B["material"]("Strap_Dark", (0.05, 0.05, 0.06))],
                  "box + tape strap across the axle line (M16-02 photo note)")


def build_control_board():
    bm = bmesh.new()
    cx, cy = BOARD_CENTRE_X_MM, BOARD_CENTRE_Y_MM
    hx, hy = BOARD_LENGTH_MM / 2, BOARD_WIDTH_MM / 2
    box(bm, cx - hx, cx + hx, cy - hy, cy + hy,
        PLATE_TOP_MM, PLATE_TOP_MM + BOARD_THICKNESS_MM, 0)
    box(bm, cx - hx + 5, cx + hx - 10, cy - hy + 3, cy + hy - 3,
        PLATE_TOP_MM + BOARD_THICKNESS_MM,
        PLATE_TOP_MM + BOARD_THICKNESS_MM + BOARD_COMPONENT_H_MM, 1)
    return finish("ControlBoard", bm,
                  [B["material"]("Board_Green", (0.0, 0.25, 0.08)),
                   B["material"]("Component_Black", (0.03, 0.03, 0.03))],
                  "Pico-class board on the plate top (M16-02 photo note)")


def build_connector_block():
    bm = bmesh.new()
    cx, cy = CONNECTOR_CENTRE_X_MM, CONNECTOR_CENTRE_Y_MM
    box(bm, cx - CONNECTOR_X_MM / 2, cx + CONNECTOR_X_MM / 2,
        cy - CONNECTOR_Y_MM / 2, cy + CONNECTOR_Y_MM / 2,
        PLATE_TOP_MM, PLATE_TOP_MM + CONNECTOR_H_MM)
    return finish("ConnectorBlock", bm,
                  [B["material"]("Connector_Orange", (0.9, 0.35, 0.02))],
                  "orange connector block by the board (M16-02 photo note)")


def build_motor(name, side):
    bm = bmesh.new()
    cy = side * MOTOR_CENTRE_Y_MM
    box(bm, -MOTOR_X_MM / 2, MOTOR_X_MM / 2,
        cy - MOTOR_Y_MM / 2, cy + MOTOR_Y_MM / 2,
        MOTOR_BOTTOM_MM, PLATE_BOTTOM_MM)
    return finish(name, bm,
                  [B["material"]("Motor_Grey", (0.25, 0.25, 0.27))],
                  "motor/gearbox block under the plate at the axle line; "
                  "top face uses the [provisional] plate bottom plane")


def build_caster():
    bm = bmesh.new()
    cx = CASTER_CENTRE_X_MM
    box(bm, cx - CASTER_BRACKET_X_MM / 2, cx + CASTER_BRACKET_X_MM / 2,
        -CASTER_BRACKET_Y_MM / 2, CASTER_BRACKET_Y_MM / 2,
        CASTER_BRACKET_BOTTOM_MM, PLATE_BOTTOM_MM, 0)
    out = bmesh.ops.create_uvsphere(
        bm, u_segments=24, v_segments=16, radius=CASTER_BALL_R_MM * MM)
    centre = Vector((cx, 0.0, FLOOR_MM + CASTER_BALL_R_MM)) * MM
    for v in out["verts"]:
        v.co += centre
    return finish("Caster", bm,
                  [B["material"]("Caster_Grey", (0.3, 0.3, 0.32))],
                  "caster under the front plate section; ball bottom on the "
                  "[derived] floor plane; bracket top uses the "
                  "[provisional] plate bottom plane")


# ---------------- checks measured back from the geometry ----------------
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


def footprint_inside_plate(ob, outline):
    lo, hi = B["bounds"](B["world_verts"](ob))
    corners = [(x, y) for x in (lo[0], hi[0]) for y in (lo[1], hi[1])]
    return all(point_in_polygon(x, y, outline) for x, y in corners)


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
    info, fit = {}, {}
    for ob in equipment:
        lo, hi = B["bounds"](B["world_verts"](ob))
        info[ob.name] = {
            "provenance": EQUIPMENT_PROVENANCE,
            "bounds_mm": {"min": [round(v, 3) for v in lo],
                          "max": [round(v, 3) for v in hi]},
        }
    for name in ("BatteryBox", "ControlBoard", "ConnectorBlock"):
        ob = bpy.data.objects[name]
        lo, _ = B["bounds"](B["world_verts"](ob))
        fit[name] = {
            "bottom_on_plate_top_mm": round(lo[2], 3),
            "bottom_on_plate_top_ok": abs(lo[2] - PLATE_TOP_MM) < 1e-6,
            "footprint_inside_plate": footprint_inside_plate(ob, outline),
        }
    for name in ("Motor_Left", "Motor_Right"):
        ob = bpy.data.objects[name]
        lo, hi = B["bounds"](B["world_verts"](ob))
        fit[name] = {
            "top_on_plate_bottom_mm": round(hi[2], 3),
            "top_on_plate_bottom_ok": abs(hi[2] - PLATE_BOTTOM_MM) < 1e-6,
            "clear_of_tire_inner_face_mm":
                round(TIRE_INNER_FACE_MM - max(abs(lo[1]), abs(hi[1])), 3),
        }
    ob = bpy.data.objects["Caster"]
    lo, hi = B["bounds"](B["world_verts"](ob))
    fit["Caster"] = {
        "bottom_on_floor_mm": round(lo[2], 3),
        "bottom_on_floor_ok": abs(lo[2] - FLOOR_MM) < 1e-3,
        "top_on_plate_bottom_ok": abs(hi[2] - PLATE_BOTTOM_MM) < 1e-6,
        "footprint_inside_plate": footprint_inside_plate(ob, outline),
    }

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


main()
