"""Shared import of candidate part meshes for the 3D Builds comparison.

Used by render_candidate.py and extract_candidate.py.  A candidate is a
set of mesh files, one per base part (BasePlate, Tire_Left, Tire_Right,
Axle), in STL or OBJ form.  The conversion defined here is the one
pre-registered in docs/m17-3dbuilds-01-preregistration/README.md
(section 2.2): the only geometric operations are the unit conversion
(mm -> m, baked into the vertices) and the axis convention below.
No dimension-fitting deformation is applied.

Axis convention: files are read with forward_axis="Y" and
up_axis="Z", the same convention build_robot_base.py writes its
model.stl with, so an imported candidate lands in the robot frame
(X: plate length, front +X; Y: axle direction; Z: up) with the origin
at the axle-centre midpoint, as long as the candidate was authored in
that frame.  Any other placement a real candidate needs must come from
the existing alignment records, not from fitting to dimensions.
"""
import os

import bpy

PART_NAMES = ("BasePlate", "Tire_Left", "Tire_Right", "Axle")
UNIT_SCALE = {"mm": 0.001, "m": 1.0}


def import_parts(part_specs, unit):
    """Import {part name: path} and return {part name: object}.

    The unit scale is baked into the vertex coordinates so the
    returned objects carry no object-level scale.
    """
    if unit not in UNIT_SCALE:
        raise ValueError(f"unknown unit: {unit!r} (expected mm or m)")
    if set(part_specs) != set(PART_NAMES):
        raise ValueError(f"part set {sorted(part_specs)} does not match "
                         f"the base parts {sorted(PART_NAMES)}")
    scale = UNIT_SCALE[unit]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objects = {}
    for name in PART_NAMES:
        path = os.path.abspath(part_specs[name])
        before = set(bpy.data.objects)
        ext = os.path.splitext(path)[1].lower()
        if ext == ".stl":
            bpy.ops.wm.stl_import(filepath=path, forward_axis="Y",
                                  up_axis="Z")
        elif ext == ".obj":
            bpy.ops.wm.obj_import(filepath=path, forward_axis="Y",
                                  up_axis="Z")
        else:
            raise ValueError(f"unsupported candidate format: {path}")
        new = [ob for ob in bpy.data.objects if ob not in before]
        if len(new) != 1:
            raise RuntimeError(f"{path}: expected exactly one imported "
                               f"object, got {len(new)}")
        ob = new[0]
        ob.name = name
        if scale != 1.0:
            for v in ob.data.vertices:
                v.co = v.co * scale
            ob.data.update()
        objects[name] = ob
    bpy.context.view_layer.update()
    return objects
