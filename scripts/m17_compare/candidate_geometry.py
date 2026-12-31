"""Pure geometry for the 3D Builds candidate conversion (no bpy).

Used by candidate_import.py, render_candidate.py and
extract_candidate.py.  Points are (x, y, z) sequences in millimetres in
the robot frame (origin at the axle-centre midpoint, X: plate length
with the front at +X, Y: axle direction, Z: up).

Hub definition (geometric).  Material names are not used (STL carries
none, and OBJ material assignments are not read), so the hub disc is
found by shape alone.  For each tire, with the axle axis
running along Y through the tire's bounding-box centre and the tire
radius being half the tire's X extent:

- the hub disc radius is assumed to be at least HUB_DISC_MARGIN_MM
  smaller than the tire radius.  Vertices further out than that belong
  to the tire body and are used neither to find the hub face nor to
  measure the diameter;
- vertices are grouped into planes by Y rounded to 0.1 mm.  A plane
  qualifies if at least HUB_PLANE_MIN_VERTS of its vertices lie between
  HUB_PLANE_MIN_RADIAL_MM and the upper limit, and the largest of those
  radii is at least HUB_MIN_RADIAL_MM.  Only planes on the outer side
  of the tire centre count;
- a plane that also holds vertices beyond the upper limit, and whose
  vertices within the limit all have the same radius (within 0.5 mm,
  with nothing inside), is the edge of the tire's bore on the sidewall
  and never qualifies;
- the hub face is the outermost qualifying plane (largest Y on the left,
  smallest Y on the right), and the hub diameter is twice the largest
  radius within the limit among that plane's vertices;
- the reported face Y is the arithmetic mean of the unrounded Y
  coordinates of that plane's vertices within the radial limit.
  Planes are identified and selected by Y rounded to 0.1 mm; the
  reported face Y is computed from the unrounded coordinates.
  hub_face_spacing is the difference between the two sides' reported
  face Y values.

Vertex positions alone cannot tell every shape apart, and these give a
wrong number rather than None: a chamfered or filleted bore edge; a
shoulder chamfer or a remeshed sidewall that puts two or more radii
within the limit on an outer plane; a chamfered or domed disc edge
(diameter too small); a disc larger than the upper limit with a smaller
recessed feature (the feature is measured); a disc smaller than the
bore and flush with the sidewall (the bore radius is reported); a
protrusion of radius 15 mm or more standing out from the disc face, such
as bolt heads or a raised ring (the face of the protrusion is measured);
the tip of a centre boss or similar on the sidewall plane (the bore edge
then has something inside it and is taken as the hub face, and the value
can coincide with the reference).  A flush disc with nothing but its rim
on the face plane is skipped: a recessed feature behind it is measured if
there is one, else the result is None.  The chosen face of each side is
written to the notes so it can be compared with the shape.

If no plane qualifies the hub is "not extractable" (None, never 0.0).

Frame check.  A candidate must already be authored in the robot frame.
Alongside the origin and tire side checks, BasePlate is checked for
a larger front than rear tire gap (at least one tire required), a
bbox centre above the axle reference (Axle or at least one tire
required), and a greater X than Z extent (BasePlate alone is enough).
Without BasePlate, orientation cannot be checked because the remaining
parts are nearly symmetric front to rear and top to bottom.  The gap
check relies on this robot's registered asymmetry (94.3 mm front,
44.3 mm rear) and must be revisited for a model with symmetric gaps.
The crescent notch's 3.0 mm drop is too fragile to detect reliably on
arbitrary meshes.  No translation or rotation is applied.  A failed
check stops the conversion with an error before any items are reported.
"""
import math

PART_NAMES = ("BasePlate", "Tire_Left", "Tire_Right", "Axle")
COMBINED_NAME = "Combined"
TIRE_NAMES = ("Tire_Left", "Tire_Right")

ITEM_NAMES = ("tire_diameter", "tire_width", "overall_width",
              "plate_width", "plate_length", "plate_end_to_tire_rear",
              "plate_end_to_tire_front", "hub_face_spacing",
              "hub_diameter", "plate_top_above_axle",
              "tire_centre_spacing")

HUB_DISC_MARGIN_MM = 5.0
HUB_PLANE_MIN_RADIAL_MM = 12.0
HUB_MIN_RADIAL_MM = 15.0
HUB_PLANE_MIN_VERTS = 4
HUB_PLANES_PER_MM = 10
HUB_BARE_RING_TOL_MM = 0.5

FRAME_TOL_MM = 1.0
MIN_EXTENT_MM = 10.0
MAX_EXTENT_MM = 5000.0


def parse_part_specs(items):
    """{part name: path} from the repeated --part NAME=PATH values.

    A repeated name is an error: letting the last one win would turn a
    typing mistake into a candidate with a missing part.
    """
    specs = {}
    for item in items:
        name, sep, path = item.partition("=")
        if not sep:
            raise ValueError(f"--part expects NAME=PATH, got {item!r}")
        if name in specs:
            raise ValueError(f"--part {name} is given more than once")
        specs[name] = path
    return specs


def bounds(pts):
    """(lo, hi) corners of the bounding box of pts.

    An axis that holds a NaN is NaN in both lo and hi: min() and max()
    alone would keep or drop a NaN depending on the vertex order.
    """
    lo, hi = [], []
    for i in range(3):
        values = [p[i] for p in pts]
        has_nan = any(math.isnan(v) for v in values)
        lo.append(math.nan if has_nan else min(values))
        hi.append(math.nan if has_nan else max(values))
    return lo, hi


def bbox_centre(pts):
    lo, hi = bounds(pts)
    return [(a + b) / 2 for a, b in zip(lo, hi)]


def width_at_x(plate_pts, plate_edges, x):
    """Y extent of the cross-section at X = x, or None if nothing
    crosses that plane.  Edges lying in the section plane contribute
    both endpoints."""
    ys = []
    for i, j in plate_edges:
        a, b = plate_pts[i], plate_pts[j]
        if a[0] == b[0]:
            if a[0] == x:
                ys.extend((a[1], b[1]))
        elif (a[0] - x) * (b[0] - x) <= 0:
            ys.append(a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]))
    if not ys:
        return None
    return max(ys) - min(ys)


def hub_measure(tire_pts, centre, side, tire_radius):
    """(face_y, diameter) for one tire, or None (see module docstring).

    side is +1 for the left tire and -1 for the right tire.
    """
    limit = tire_radius - HUB_DISC_MARGIN_MM
    planes, shared = {}, set()
    for p in tire_pts:
        r = math.hypot(p[0] - centre[0], p[2] - centre[2])
        key = round(p[1] * HUB_PLANES_PER_MM)
        if r > limit:
            shared.add(key)
        else:
            planes.setdefault(key, []).append((r, p[1]))
    faces = {}
    for key, verts in planes.items():
        if side * (key / HUB_PLANES_PER_MM - centre[1]) <= 0:
            continue
        radii = [r for r, _ in verts]
        ring = [r for r in radii if r >= HUB_PLANE_MIN_RADIAL_MM]
        if len(ring) < HUB_PLANE_MIN_VERTS or max(ring) < HUB_MIN_RADIAL_MM:
            continue
        if key in shared and max(radii) - min(radii) <= HUB_BARE_RING_TOL_MM:
            continue
        faces[key] = verts
    if not faces:
        return None
    verts = faces[max(faces) if side > 0 else min(faces)]
    face_y = sum(y for _, y in verts) / len(verts)
    return face_y, 2.0 * max(r for r, _ in verts)


def part_centres(pts):
    """Bounding-box centres of the parts the frame check looks at."""
    return {name: bbox_centre(pts[name])
            for name in TIRE_NAMES + ("Axle",) if name in pts}


def validate_frame(centres, tol_mm=FRAME_TOL_MM):
    """Reasons why the candidate is not in the robot frame (empty: ok).

    centres is {part name: bbox centre} for whichever of Tire_Left,
    Tire_Right and Axle exist.  The axle centre (the Axle's, else the
    midpoint of both tires) must be at the origin within tol_mm on each
    axis; the left tire must be at +Y and the right tire at -Y.  With a
    single tire and no axle only the side can be checked.
    """
    failures = []
    axle = centres.get("Axle")
    source = "Axle centre"
    if axle is None and all(name in centres for name in TIRE_NAMES):
        axle = [(a + b) / 2 for a, b in zip(centres["Tire_Left"],
                                            centres["Tire_Right"])]
        source = "midpoint of the tire centres"
    if axle is not None and any(abs(v) > tol_mm for v in axle):
        failures.append(f"{source} is at ({axle[0]:.3f}, {axle[1]:.3f}, "
                        f"{axle[2]:.3f}) mm, not at the origin within "
                        f"{tol_mm} mm")
    if "Tire_Left" in centres and not centres["Tire_Left"][1] > 0:
        failures.append(f"Tire_Left centre Y is "
                        f"{centres['Tire_Left'][1]:.3f} mm, expected > 0")
    if "Tire_Right" in centres and not centres["Tire_Right"][1] < 0:
        failures.append(f"Tire_Right centre Y is "
                        f"{centres['Tire_Right'][1]:.3f} mm, expected < 0")
    return failures


def validate_orientation(pts, tol_mm=FRAME_TOL_MM):
    """Return orientation failure reasons for the available parts.

    pts maps part names to points in mm.  Non-finite coordinates make
    validation impossible and stop the orientation check.  The tolerance is
    an uncertainty band for the gap difference and the relative plate centre Z.  It shares
    the origin tolerance's numerical value but serves a different purpose:
    a 1 mm gap difference corresponds to a 0.5 mm relative plate X shift.

    The measured top is at +13.2 mm.  The +11.7 mm plate centre is derived
    from the provisional 3.0 mm thickness.  Check only the sign outside
    the uncertainty band.  For the axis check, the registered 206.3 mm
    length and provisional 3.0 mm thickness motivate comparing extents
    without requiring a match to either dimension.
    """
    for name, points in pts.items():
        if any(not math.isfinite(coord) for point in points for coord in point):
            return [f"non-finite coordinate in {name}"]

    if "BasePlate" not in pts:
        return []

    failures = []
    plate_lo, plate_hi = bounds(pts["BasePlate"])
    tire_boxes = [bounds(pts[name]) for name in TIRE_NAMES if name in pts]
    if tire_boxes:
        front_gap = plate_hi[0] - max(hi[0] for _, hi in tire_boxes)
        rear_gap = min(lo[0] for lo, _ in tire_boxes) - plate_lo[0]
        difference = front_gap - rear_gap
        gaps = f"front gap {front_gap:.3f} mm, rear gap {rear_gap:.3f} mm"
        if difference < -tol_mm:
            failures.append("inconsistent with the registered front/rear "
                            f"relationship ({gaps})")
        elif abs(difference) <= tol_mm:
            failures.append("cannot verify front/rear orientation because "
                            f"the gaps are nearly equal ({gaps})")

    if "Axle" in pts or tire_boxes:
        if "Axle" in pts:
            ref_z = bbox_centre(pts["Axle"])[2]
        else:
            ref_z = sum((lo[2] + hi[2]) / 2 for lo, hi in tire_boxes) / len(tire_boxes)
        plate_z = (plate_lo[2] + plate_hi[2]) / 2
        height = plate_z - ref_z
        centres = f"plate centre Z {plate_z:.3f} mm, reference Z {ref_z:.3f} mm"
        if height < -tol_mm:
            failures.append("inconsistent with the registered up/down "
                            f"relationship ({centres})")
        elif abs(height) <= tol_mm:
            failures.append(f"cannot verify up/down orientation ({centres})")

    x_extent = plate_hi[0] - plate_lo[0]
    z_extent = plate_hi[2] - plate_lo[2]
    if x_extent <= z_extent:
        failures.append("BasePlate length is not aligned with X "
                        f"(X extent {x_extent:.3f} mm, Z extent {z_extent:.3f} mm)")
    return failures


def check_frame(pts):
    """Check the origin, tire sides and orientation on the available parts.

    Returns True if there is a tire or axle and all applicable checks pass.
    Returns False if there is no tire or axle and any plate passes the
    extent check.  Raises ValueError on any failure.
    """
    centres = part_centres(pts)
    failures = validate_frame(centres) + validate_orientation(pts)
    if failures:
        raise ValueError("candidate is not in the robot frame: "
                         + "; ".join(failures))
    return bool(centres)


def validate_dimensions(lo, hi):
    """Reject non-finite bounds, and a model whose overall size points
    to a wrong --unit.
    """
    if not all(math.isfinite(v) for v in (*lo, *hi)):
        raise ValueError(f"non-finite coordinate in the model (bounds "
                         f"lo={tuple(lo)}, hi={tuple(hi)}); check the input "
                         "files")
    largest = max(b - a for a, b in zip(lo, hi))
    if not MIN_EXTENT_MM <= largest <= MAX_EXTENT_MM:
        raise ValueError(
            f"largest model extent is {largest:.3f} mm (expected "
            f"{MIN_EXTENT_MM:g}-{MAX_EXTENT_MM:g} mm); --unit probably "
            "does not match the unit of the input files")


def missing_parts(pts):
    return [name for name in PART_NAMES if name not in pts]


def extract_dimensions(pts, plate_edges):
    """Measure the 11 registered items from whatever parts exist.

    pts is {part name: points}; plate_edges are the BasePlate edges as
    index pairs into its points (ignored without a BasePlate).  Returns
    (values, notes).  An item whose parts are missing is None with the
    reason in notes.  Raises ValueError if the frame check fails.
    """
    values = dict.fromkeys(ITEM_NAMES)
    notes = []
    if COMBINED_NAME in pts:
        if len(pts) != 1:
            raise ValueError("Combined cannot be mixed with other parts")
        notes.append("all items not extractable: a single combined mesh "
                     "cannot be measured part by part")
        return values, notes
    unknown = sorted(set(pts) - set(PART_NAMES))
    if unknown:
        raise ValueError(f"unknown parts: {unknown}")
    check_frame(pts)
    centres = part_centres(pts)
    tires = [name for name in TIRE_NAMES if name in pts]
    plate = pts.get("BasePlate")
    missing = ", ".join(missing_parts(pts))
    if missing:
        notes.append(f"missing parts: {missing}")

    def unavailable(items, reason):
        notes.append(f"{', '.join(items)} not extractable: {reason}")

    if tires:
        lo, hi = bounds(pts[tires[0]])
        values["tire_diameter"] = hi[0] - lo[0]
        values["tire_width"] = hi[1] - lo[1]
        if tires[0] != "Tire_Left":
            notes.append("tire_diameter, tire_width measured on "
                         "Tire_Right because Tire_Left is missing")
    else:
        unavailable(("tire_diameter", "tire_width"), "no tire")

    pair_items = ("overall_width", "tire_centre_spacing",
                  "hub_face_spacing", "hub_diameter")
    if len(tires) == 2:
        boxes = [bounds(pts[name]) for name in TIRE_NAMES]
        values["overall_width"] = (max(hi[1] for _, hi in boxes)
                                   - min(lo[1] for lo, _ in boxes))
        values["tire_centre_spacing"] = abs(centres["Tire_Left"][1]
                                            - centres["Tire_Right"][1])
        hubs = []
        for name, side in zip(TIRE_NAMES, (+1, -1)):
            lo, hi = bounds(pts[name])
            hubs.append(hub_measure(pts[name], centres[name], side,
                                    (hi[0] - lo[0]) / 2))
        for name, hub in zip(TIRE_NAMES, hubs):
            if hub is not None:
                notes.append(f"{name} hub face plane at Y = {hub[0]:.3f} mm, "
                             f"diameter {hub[1]:.3f} mm")
        if None in hubs:
            unavailable(("hub_face_spacing", "hub_diameter"),
                        "no hub face plane found on at least one tire")
        else:
            left, right = hubs
            values["hub_face_spacing"] = left[0] - right[0]
            values["hub_diameter"] = (left[1] + right[1]) / 2
    else:
        unavailable(pair_items, "both tires are required")

    plate_items = ("plate_width", "plate_length", "plate_end_to_tire_rear",
                   "plate_end_to_tire_front", "plate_top_above_axle")
    if plate is None:
        unavailable(plate_items, "no BasePlate")
        return values, notes
    plo, phi = bounds(plate)
    values["plate_length"] = phi[0] - plo[0]

    refs = ([centres["Axle"]] if "Axle" in centres
            else [centres[name] for name in tires])
    if refs:
        ref_x = sum(c[0] for c in refs) / len(refs)
        ref_z = sum(c[2] for c in refs) / len(refs)
        values["plate_top_above_axle"] = phi[2] - ref_z
        values["plate_width"] = width_at_x(plate, plate_edges, ref_x)
        if "Axle" not in centres:
            notes.append("plate_width, plate_top_above_axle use the tire "
                         "centres because Axle is missing")
        if values["plate_width"] is None:
            unavailable(("plate_width",),
                        f"the plate does not cross X = {ref_x:.3f} mm")
    else:
        unavailable(("plate_width", "plate_top_above_axle"),
                    "no Axle or tire to locate the axle")

    if tires:
        boxes = [bounds(pts[name]) for name in tires]
        values["plate_end_to_tire_rear"] = (
            min(lo[0] for lo, _ in boxes) - plo[0])
        values["plate_end_to_tire_front"] = (
            phi[0] - max(hi[0] for _, hi in boxes))
        if len(tires) == 1:
            notes.append(f"plate_end_to_tire_rear, plate_end_to_tire_front "
                         f"use {tires[0]} only")
    else:
        unavailable(("plate_end_to_tire_rear", "plate_end_to_tire_front"),
                    "no tire")
    return values, notes
