# Scorer-side geometry check. Run with Blender:
#   run-blender.sh --background --python gate_check.py -- --obj model.obj
# Prints GATE_JSON with per-object stats.
import bpy, bmesh, json, sys
from mathutils import Vector
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:]
obj_path = argv[argv.index("--obj") + 1]

bpy.ops.wm.read_factory_settings(use_empty=True)
# The OBJ pack frame has X along the plate, Y along the axle, and Z up.
# The importer is pinned to forward -Z / up Y, which maps OBJ (x, y, z)
# to Blender (x, -z, y). The centre_mm values in GATE_JSON are in this
# imported frame. Property names differ by Blender version
# (forward_axis/up_axis in 4.0.2, axis_forward/axis_up in others), so
# set whichever the running Blender exposes.
def _import_obj(path):
    op = bpy.ops.wm.obj_import
    names = {prop.identifier for prop in op.get_rna_type().properties}
    kwargs = {}
    if "forward_axis" in names:
        kwargs["forward_axis"] = "NEGATIVE_Z"
    if "up_axis" in names:
        kwargs["up_axis"] = "Y"
    if "axis_forward" in names:
        kwargs["axis_forward"] = "-Z"
    if "axis_up" in names:
        kwargs["axis_up"] = "Y"
    op(filepath=path, **kwargs)


_import_obj(obj_path)

result = {"objects": {}, "pairs": {}}
objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
trees = {}
for o in objs:
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev)
    bm = bmesh.new()
    bm.from_mesh(me)
    nonmanifold = sum(1 for e in bm.edges if not e.is_manifold)
    degen = sum(1 for f in bm.faces if f.calc_area() == 0.0)
    try:
        vol = bm.calc_volume(signed=False)
    except Exception:
        vol = -1.0
    ws = [o.matrix_world @ Vector(c) for c in o.bound_box]
    xs = [v.x for v in ws]; ys = [v.y for v in ws]; zs = [v.z for v in ws]
    result["objects"][o.name] = {
        "nonmanifold_edges": nonmanifold,
        "degenerate_faces": degen,
        "volume_m3": vol,
        "bbox_mm": {"x": [min(xs)*1000, max(xs)*1000],
                    "y": [min(ys)*1000, max(ys)*1000],
                    "z": [min(zs)*1000, max(zs)*1000]},
        "centre_mm": [(min(xs)+max(xs))/2*1000, (min(ys)+max(ys))/2*1000, (min(zs)+max(zs))/2*1000],
    }
    trees[o.name] = BVHTree.FromObject(o, dg)
    bm.free()

names = list(trees.keys())
for i in range(len(names)):
    for j in range(i+1, len(names)):
        ov = trees[names[i]].overlap(trees[names[j]])
        result["pairs"][f"{names[i]}|{names[j]}"] = len(ov)

print("GATE_JSON: " + json.dumps(result))
