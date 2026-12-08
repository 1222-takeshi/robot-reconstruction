"""Pure-Python geometry and dimension checks for rubric v2."""

# The OBJ pack frame is in metres: X along the plate, Y along the axle,
# and Z up. Blender's OBJ import with forward -Z and up Y maps (x, y, z)
# to (x, -z, y), so the imported axle runs along index 2.
IMPORTED_AXLE_AXIS = 2
COAXIAL_AXES = (0, 1)
REQUIRED_PARTS = ("BasePlate", "Tire_Left", "Tire_Right", "Axle")

DIMENSION_KEYS = (
    "tire_diameter_mm", "tire_width_mm", "overall_width_mm",
    "plate_width_mm", "plate_length_mm",
    "plate_end_to_tire_rear_mm", "plate_end_to_tire_front_mm",
    "hub_face_spacing_mm", "hub_diameter_mm", "plate_top_above_axle_mm",
    "tire_centre_spacing_mm",
)
END_GAPS = ("plate_end_to_tire_rear_mm", "plate_end_to_tire_front_mm")
PERTURBATIONS = {
    "plate_length+10": ("plate_length_mm", 10.0),
    "tire_diameter+4": ("tire_diameter_mm", 4.0),
}


def band(ref):
    return max(0.5, 0.02 * abs(ref))


def obj_to_imported(c):
    return (c[0], -c[2], c[1])


def coaxial_check(centres_mm, tol=0.5):
    """Compare tire and axle bounding-box centres in imported-frame mm."""
    parts = {}
    for prefix in REQUIRED_PARTS[1:]:
        centre = centres_mm.get(prefix)
        if centre is None:
            centre = next(
                (value for name, value in centres_mm.items()
                 if name.startswith(prefix) and value is not None),
                None,
            )
        parts[prefix] = centre
    missing = [part for part, centre in parts.items() if centre is None]
    if missing:
        return False, {"missing_parts": missing}

    axle = parts["Axle"]
    offsets = {
        tire: [parts[tire][axis] - axle[axis] for axis in COAXIAL_AXES]
        for tire in ("Tire_Left", "Tire_Right")
    }
    ok = all(abs(value) <= tol for offset in offsets.values() for value in offset)
    return ok, {"axes": COAXIAL_AXES, "offsets_mm": offsets, "tolerance_mm": tol}


def _obj_records(text):
    for line in text.splitlines():
        fields = line.partition("#")[0].split(None, 1)
        if len(fields) == 2 and fields[0] in ("o", "v"):
            yield fields[0], fields[1].strip()


def parse_obj_objects(text):
    """Report OBJ-frame bounding boxes and their centres in millimetres."""
    vertices = {}
    name = ""
    for record, value in _obj_records(text):
        if record == "o":
            name = value
            vertices.setdefault(name, [])
        else:
            vertices.setdefault(name, []).append(
                tuple(float(c) * 1000 for c in value.split()[:3])
            )

    objects = {}
    for name, points in vertices.items():
        if not points:
            objects[name] = {
                "centre_obj_mm": None, "bbox_obj_mm": None, "n_vertices": 0,
            }
            continue
        bbox = {
            axis: [min(coords), max(coords)]
            for axis, coords in zip("xyz", zip(*points))
        }
        objects[name] = {
            "centre_obj_mm": [(lo + hi) / 2 for lo, hi in bbox.values()] or None,
            "bbox_obj_mm": bbox,
            "n_vertices": len(points),
        }
    return objects


def obj_vertex_span_mm(text):
    """Return the global OBJ-frame span in millimetres along X, Y and Z."""
    points = [
        tuple(float(c) for c in value.split()[:3])
        for record, value in _obj_records(text) if record == "v"
    ]
    if not points:
        return (0.0, 0.0, 0.0)
    return tuple((max(coords) - min(coords)) * 1000 for coords in zip(*points))


def export_checks(text, expected_overall_width_mm=151.8):
    span = obj_vertex_span_mm(text)
    width = span[1]
    names = {value for record, value in _obj_records(text) if record == "o"}
    missing = [part for part in REQUIRED_PARTS
               if not any(name.startswith(part) for name in names)]
    return {
        "unit_ok": abs(width - expected_overall_width_mm) <= 0.15 * expected_overall_width_mm,
        "objects_ok": not missing,
        "details": {
            "span_obj_mm": span,
            "expected_overall_width_mm": expected_overall_width_mm,
            "object_names": sorted(names),
            "missing_parts": missing,
        },
    }


def perturbation_expected_check(pert_name, base_dims, pert_dims):
    key, delta = PERTURBATIONS[pert_name]
    detail = {}
    for dim in DIMENSION_KEYS:
        base = base_dims.get(dim)
        pert = pert_dims.get(dim)
        if dim == key:
            low, high = delta - band(delta), delta + band(delta)
        elif dim in END_GAPS:
            if pert_name == "plate_length+10":
                low, high = -band(delta), delta + band(delta)
            else:
                low, high = -2.0 - band(2.0), -2.0 + band(2.0)
        elif base is not None:
            low, high = -band(base), band(base)
        else:
            low, high = None, None
        shift = pert - base if pert is not None and base is not None else None
        detail[dim] = {
            "shift_mm": shift,
            "allowed_shift_mm": [low, high],
            "ok": shift is not None and low <= shift <= high,
        }

    if pert_name == "plate_length+10":
        rear, front = (detail[dim]["shift_mm"] for dim in END_GAPS)
        total = rear + front if rear is not None and front is not None else None
        tol = 2 * band(delta)
        detail["end_gap_sum"] = {
            "shift_mm": total,
            "allowed_shift_mm": [delta - tol, delta + tol],
            "ok": total is not None and abs(total - delta) <= tol,
        }
    return all(check["ok"] for check in detail.values()), detail
