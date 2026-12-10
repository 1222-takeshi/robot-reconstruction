"""Render the maintained robot model from selected ARKit poses (Blender).

Run inside Blender (background mode), e.g. via run_cycle.sh.  Builds the
current model from the model scripts loaded as libraries (same loader
pattern as build_robot_top.py), in one of two variants
(--model-variant):

- base (default)  BasePlate, Tire_Left, Tire_Right and Axle from
                  scripts/m17_model/build_robot_base.py
- full            the base parts plus BatteryBox, ControlBoard,
                  ConnectorBlock, Motor_Left, Motor_Right and Caster
                  from scripts/m17_model/build_robot_top.py
                  (--top-script).  The base parts are built by the base
                  namespace the top script loads itself (the file next
                  to it), not by --base-script.  The equipment
                  dimensions are estimates, as documented there.

Then for every selected frame places the camera at the frame's ARKit pose transformed
into the robot frame (see alignment.py) and renders, on the ARKit
depth grid (256x192) with the frame's intrinsics scaled to it:

- render_all.png   whole-robot silhouette (white on black)
- render_id.png    visible-part ID pass: all parts present, each part
                   in a unique flat object colour
                   (compare_logic.PART_ID_COLORS), so per-part
                   measurements only ever count pixels where that part
                   is actually visible in the full scene.  Rendered
                   with the Raw view transform and no dithering, so the
                   PNG holds the table values rather than tone-mapped
                   ones

plus bbox.json (model bounding box in the robot frame, metres) and
render_log.json (model variant and camera parameters actually used
per view).

Silhouettes use the Workbench engine with flat shading.  The vertical
focal length is reproduced through the render pixel aspect ratio
(compare_logic.pixel_aspect_ratio); for Capture A fx == fy, so the
ratio is 1.
"""
import argparse
import json
import os
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import alignment as al
import compare_logic as cl


def load_library(path):
    """Execute a model script with its trailing main() call removed."""
    filename = os.path.basename(path)
    lines = open(path).read().splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines or lines[-1].strip() != "main()":
        raise RuntimeError(f"{filename} does not end with main(); "
                           "refusing to load it as a library")
    lines.pop()
    ns = {"__name__": os.path.splitext(filename)[0], "__file__": path}
    exec(compile("\n".join(lines), path, "exec"), ns)
    return ns


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--selection", required=True)
    p.add_argument("--base-script", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--model-variant", choices=sorted(cl.MODEL_VARIANTS),
                   default="base")
    p.add_argument("--top-script", help="required with --model-variant full")
    args = p.parse_args(argv)
    if args.model_variant == "full" and not args.top_script:
        p.error("--top-script is required with --model-variant full")
    return args


def build_model(base, top=None):
    """Build the parts keyed by name; with `top`, add its equipment."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    plate = base["build_plate"](base["PLATE_LENGTH_MM"], base["TIRE_DIAMETER_MM"])
    left = base["build_tire"]("Tire_Left", +1, base["TIRE_DIAMETER_MM"])
    right = base["build_tire"]("Tire_Right", -1, base["TIRE_DIAMETER_MM"])
    axle = base["build_axle"]()
    objects = {"BasePlate": plate, "Tire_Left": left, "Tire_Right": right,
               "Axle": axle}
    if top is not None:
        for ob in (top["build_battery_box"](), top["build_control_board"](),
                   top["build_connector_block"](),
                   top["build_motor"]("Motor_Left", +1),
                   top["build_motor"]("Motor_Right", -1),
                   top["build_caster"]()):
            objects[ob.name] = ob
    bpy.context.view_layer.update()
    return objects


def model_bbox(objects):
    pts = [ob.matrix_world @ v.co for ob in objects.values()
           for v in ob.data.vertices]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    return {"min_m": lo, "max_m": hi}


def setup_scene():
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    shading = scene.display.shading
    shading.light = "FLAT"
    if hasattr(scene.display, "render_aa"):
        scene.display.render_aa = "OFF"
    scene.world = bpy.data.worlds.new("Black")
    scene.world.color = (0.0, 0.0, 0.0)
    scene.render.film_transparent = False
    return scene


def render_view(scene, objects, view, out_dir):
    w, h = view["depth_size"]
    (fx, cx), (fy, cy) = al.scale_intrinsics(
        view["camera_intrinsics"], view["rgb_size"], (w, h))
    aspect = cl.pixel_aspect_ratio(fx, fy)
    cam_data = bpy.data.cameras.new("CmpCam")
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.sensor_width = 36.0
    cam_data.lens = fx * 36.0 / w
    cam_data.shift_x = (w / 2.0 - cx) / w
    cam_data.shift_y = (cy - h / 2.0) / (w * aspect)
    cam_data.clip_start = 0.01
    cam_data.clip_end = 10.0
    cam = bpy.data.objects.new("CmpCam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    rot = view["camera_rotation_robot"]
    mat = Matrix(((rot[0][0], rot[0][1], rot[0][2]),
                  (rot[1][0], rot[1][1], rot[1][2]),
                  (rot[2][0], rot[2][1], rot[2][2])))
    loc = Vector(view["camera_position_robot_m"])
    cam.matrix_world = Matrix.Translation(loc) @ mat.to_4x4()
    scene.render.resolution_x = w
    scene.render.resolution_y = h
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x = 1.0
    scene.render.pixel_aspect_y = aspect
    stem = f"frame_{view['frame_index']:06d}"
    shading = scene.display.shading
    shading.color_type = "SINGLE"
    shading.single_color = (1.0, 1.0, 1.0)
    scene.render.filepath = os.path.join(out_dir, f"{stem}_render_all.png")
    bpy.ops.render.render(write_still=True)
    for name, ob in objects.items():
        ob.color = tuple(c / 255 for c in cl.PART_ID_COLORS[name]) + (1.0,)
    shading.color_type = "OBJECT"
    scene.render.filepath = os.path.join(out_dir, f"{stem}_render_id.png")
    # The default view transform shifts flat colours too far to decode;
    # restore it afterwards so the silhouette pass is unaffected.
    view_transform = scene.view_settings.view_transform
    dither = scene.render.dither_intensity
    scene.view_settings.view_transform = "Raw"
    scene.render.dither_intensity = 0.0
    bpy.ops.render.render(write_still=True)
    scene.view_settings.view_transform = view_transform
    scene.render.dither_intensity = dither
    log = {"frame_index": view["frame_index"], "lens_mm": cam_data.lens,
           "shift_x": cam_data.shift_x, "shift_y": cam_data.shift_y,
           "pixel_aspect_y": aspect,
           "scaled_intrinsics": {"fx": fx, "fy": fy, "cx": cx, "cy": cy}}
    bpy.data.objects.remove(cam, do_unlink=True)
    bpy.data.cameras.remove(cam_data)
    return log


def main():
    args = parse_args()
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    with open(args.selection) as f:
        selection = json.load(f)
    if args.model_variant == "full":
        top = load_library(os.path.abspath(args.top_script))
        objects = build_model(top["B"], top)
    else:
        objects = build_model(load_library(os.path.abspath(args.base_script)))
    parts = cl.MODEL_VARIANTS[args.model_variant]
    if set(objects) != set(parts):
        raise RuntimeError(f"built parts {sorted(objects)} do not match "
                           f"variant {args.model_variant}")
    scene = setup_scene()
    with open(os.path.join(out, "bbox.json"), "w") as f:
        json.dump(model_bbox(objects), f, indent=1)
    logs = [{"model_variant": args.model_variant,
             **render_view(scene, objects, view, out)}
            for view in selection["selected"]]
    with open(os.path.join(out, "render_log.json"), "w") as f:
        json.dump(logs, f, indent=1)
    print(f"RENDER_VIEWS_DONE variant={args.model_variant} "
          f"views={len(logs)} out={out}")


main()
