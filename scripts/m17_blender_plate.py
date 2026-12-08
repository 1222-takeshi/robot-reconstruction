"""Build and export a dimension-driven test plate in Blender."""

import argparse
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector


PLATE_LENGTH_MM = 206.3  # X, measured, M16-02 measured set.
PLATE_WIDTH_MM = 99.3  # Y, measured, M16-02 measured set.
PLATE_THICKNESS_MM = 6.0  # PROVISIONAL test value, absent from the measured set.
HOLE_DIAMETER_MM = 4.0  # PROVISIONAL test diameter, not measured.
HOLE_INSET_X_MM = 20.0  # PROVISIONAL X inset of hole centres, not measured.
HOLE_INSET_Y_MM = 15.0  # PROVISIONAL Y inset of hole centres, not measured.

MM = 0.001  # Metres per millimetre.


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plate-width-mm", type=float, default=PLATE_WIDTH_MM)
    parser.add_argument("--out-dir", type=Path, default=Path("./out"))
    parser.add_argument("--prefix", default="plate")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    minimum_width = 2 * HOLE_INSET_Y_MM + HOLE_DIAMETER_MM
    if not math.isfinite(args.plate_width_mm) or args.plate_width_mm <= minimum_width:
        parser.error(f"--plate-width-mm must be finite and greater than {minimum_width:g}")
    if args.prefix in {"", ".", ".."} or Path(args.prefix).name != args.prefix:
        parser.error("--prefix must be a non-empty filename stem")
    return args


def select_only(obj):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def build_plate(width_mm):
    length = PLATE_LENGTH_MM * MM
    width = width_mm * MM
    thickness = PLATE_THICKNESS_MM * MM
    radius = HOLE_DIAMETER_MM * MM / 2
    x_offset = length / 2 - HOLE_INSET_X_MM * MM
    y_offset = width / 2 - HOLE_INSET_Y_MM * MM

    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, thickness / 2))
    plate = bpy.context.object
    plate.name = "BasePlate"
    plate.scale = (length, width, thickness)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    for x in (-x_offset, x_offset):
        for y in (-y_offset, y_offset):
            bpy.ops.mesh.primitive_cylinder_add(
                vertices=64, radius=radius, depth=thickness * 3,
                location=(x, y, thickness / 2),
            )
            cutter = bpy.context.object
            cutter_mesh = cutter.data
            select_only(plate)
            cut = plate.modifiers.new(name="Through hole", type="BOOLEAN")
            cut.operation = "DIFFERENCE"
            cut.solver = "EXACT"
            cut.object = cutter
            bpy.ops.object.modifier_apply(modifier=cut.name)
            bpy.data.objects.remove(cutter, do_unlink=True)
            bpy.data.meshes.remove(cutter_mesh)

    return plate


def export_plate(plate, stl_path, obj_path):
    select_only(plate)
    if "stl_export" in dir(bpy.ops.wm):
        stl_status = bpy.ops.wm.stl_export(
            filepath=str(stl_path), export_selected_objects=True
        )
    else:
        stl_status = bpy.ops.export_mesh.stl(filepath=str(stl_path), use_selection=True)
    if "FINISHED" not in stl_status:
        raise RuntimeError(f"STL export failed for {stl_path}")

    # Keep Z up in the OBJ so its coordinates match the STL and the scene.
    if "obj_export" in dir(bpy.ops.wm):
        obj_status = bpy.ops.wm.obj_export(
            filepath=str(obj_path), export_selected_objects=True,
            export_materials=False, forward_axis="NEGATIVE_Y", up_axis="Z",
        )
    else:
        obj_status = bpy.ops.export_scene.obj(
            filepath=str(obj_path), use_selection=True, use_materials=False,
            axis_forward="-Y", axis_up="Z",
        )
    if "FINISHED" not in obj_status:
        raise RuntimeError(f"OBJ export failed for {obj_path}")


def render_plate(scene, png_path):
    bpy.ops.object.camera_add(location=(260 * MM, -220 * MM, 210 * MM))
    camera = bpy.context.object
    centre = Vector((0, 0, PLATE_THICKNESS_MM * MM / 2))
    camera.rotation_euler = (centre - camera.location).to_track_quat("-Z", "Y").to_euler()
    camera.data.type = "PERSP"
    camera.data.lens = 45
    camera.data.clip_start = MM
    scene.camera = camera

    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = 640
    scene.render.resolution_y = 480
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(png_path)
    try:
        status = bpy.ops.render.render(write_still=True)
    except RuntimeError as error:
        print(f"Render failed: {error}", file=sys.stderr)
        return None
    return png_path if "FINISHED" in status and png_path.is_file() else None


def main():
    args = parse_args()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stl_path = out_dir / f"{args.prefix}.stl"
    obj_path = out_dir / f"{args.prefix}.obj"
    png_path = out_dir / f"{args.prefix}.png"

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    plate = build_plate(args.plate_width_mm)

    bpy.context.view_layer.update()
    corners = [plate.matrix_world @ Vector(corner) for corner in plate.bound_box]
    x, y, z = [
        (max(corner[axis] for corner in corners)
         - min(corner[axis] for corner in corners)) / MM
        for axis in range(3)
    ]
    plate.data.calc_loop_triangles()
    triangles = len(plate.data.loop_triangles)
    polygons = len(plate.data.polygons)

    export_plate(plate, stl_path, obj_path)
    render_path = render_plate(scene, png_path)
    if render_path is None:
        raise RuntimeError("render failed")
    print(f"BBOX_MM X={x:.3f} Y={y:.3f} Z={z:.3f}")
    print(f"TRIANGLES={triangles}")
    print(f"POLYGONS={polygons}")
    print(f"RENDER={render_path or 'NONE'}")
    print(f"EXPORT_STL={stl_path}")
    print(f"EXPORT_OBJ={obj_path}", flush=True)


if __name__ == "__main__":
    main()
