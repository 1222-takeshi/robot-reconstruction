"""Render the maintained base model from selected ARKit poses (Blender).

Run inside Blender (background mode), e.g. via run_cycle.sh.  Builds the
current model with scripts/m17_model/build_robot_base.py loaded as a
library (same loader pattern as build_robot_top.py), then for every
selected frame places the camera at the frame's ARKit pose transformed
into the robot frame (see alignment.py) and renders:

- render_all.png        whole-robot silhouette (white on black)
- render_<Part>.png     per-part silhouettes (BasePlate, Tire_Left,
                        Tire_Right, Axle)

plus bbox.json (model bounding box in the robot frame, metres) and
render_log.json (camera parameters actually used per view).

The render grid is the ARKit depth grid (256x192): the comparison is
computed on that grid, with the frame's intrinsics scaled to it
(alignment.scale_intrinsics).  Silhouettes use the Workbench engine
with flat single-colour shading; anti-aliasing is disabled where the
build exposes the setting, and the comparison thresholds at 50%.
"""
import argparse
import json
import os
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import alignment as al

PARTS = ("BasePlate", "Tire_Left", "Tire_Right", "Axle")


def load_base(path):
    lines = open(path).read().splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines or lines[-1].strip() != "main()":
        raise RuntimeError("build_robot_base.py does not end with main(); "
                           "refusing to load it as a library")
    lines.pop()
    ns = {"__name__": "build_robot_base", "__file__": path}
    exec(compile("\n".join(lines), path, "exec"), ns)
    return ns


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--selection", required=True)
    p.add_argument("--base-script", required=True)
    p.add_argument("--out-dir", required=True)
    return p.parse_args(argv)


def build_model(base):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    plate = base["build_plate"](base["PLATE_LENGTH_MM"], base["TIRE_DIAMETER_MM"])
    left = base["build_tire"]("Tire_Left", +1, base["TIRE_DIAMETER_MM"])
    right = base["build_tire"]("Tire_Right", -1, base["TIRE_DIAMETER_MM"])
    axle = base["build_axle"]()
    bpy.context.view_layer.update()
    return {"BasePlate": plate, "Tire_Left": left, "Tire_Right": right,
            "Axle": axle}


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
    shading.color_type = "SINGLE"
    shading.single_color = (1.0, 1.0, 1.0)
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
    cam_data = bpy.data.cameras.new("CmpCam")
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.sensor_width = 36.0
    cam_data.lens = fx * 36.0 / w
    cam_data.shift_x = (w / 2.0 - cx) / w
    cam_data.shift_y = (cy - h / 2.0) / w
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
    stem = f"frame_{view['frame_index']:06d}"
    log = {"frame_index": view["frame_index"], "lens_mm": cam_data.lens,
           "shift_x": cam_data.shift_x, "shift_y": cam_data.shift_y,
           "scaled_intrinsics": {"fx": fx, "fy": fy, "cx": cx, "cy": cy}}
    for part in ("all",) + PARTS:
        for name, ob in objects.items():
            ob.hide_render = part != "all" and name != part
        scene.render.filepath = os.path.join(
            out_dir, f"{stem}_render_{part}.png")
        bpy.ops.render.render(write_still=True)
    for ob in objects.values():
        ob.hide_render = False
    bpy.data.objects.remove(cam, do_unlink=True)
    bpy.data.cameras.remove(cam_data)
    return log


def main():
    args = parse_args()
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    with open(args.selection) as f:
        selection = json.load(f)
    base = load_base(os.path.abspath(args.base_script))
    objects = build_model(base)
    scene = setup_scene()
    with open(os.path.join(out, "bbox.json"), "w") as f:
        json.dump(model_bbox(objects), f, indent=1)
    logs = [render_view(scene, objects, view, out)
            for view in selection["selected"]]
    with open(os.path.join(out, "render_log.json"), "w") as f:
        json.dump(logs, f, indent=1)
    print(f"RENDER_VIEWS_DONE views={len(logs)} out={out}")


main()
