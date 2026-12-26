"""Pure-stdlib logic shared by the M17-08 comparison tools and tests."""
import json
import math
from pathlib import Path

SECTOR_NAMES = ("front", "front-left", "left", "rear-left",
                "rear", "rear-right", "right", "front-right")

# Flat object colours of the visible-part ID pass (8-bit RGB as written
# to the PNG).  Every channel is one of ID_LEVELS, so a decoded pixel
# tolerates small deviations but not a colour-managed (tone-mapped)
# render.  Black is the background and must never be a part colour.
ID_LEVELS = (0, 128, 255)
PART_ID_COLORS = {
    "BasePlate": (255, 0, 0),
    "Tire_Left": (0, 255, 0),
    "Tire_Right": (0, 0, 255),
    "Axle": (255, 255, 0),
    "BatteryBox": (255, 0, 255),
    "ControlBoard": (0, 255, 255),
    "ConnectorBlock": (255, 128, 0),
    "Motor_Left": (128, 0, 255),
    "Motor_Right": (0, 128, 0),
    "Caster": (255, 255, 255),
}
BASE_PARTS = ("BasePlate", "Tire_Left", "Tire_Right", "Axle")
FULL_PARTS = BASE_PARTS + ("BatteryBox", "ControlBoard", "ConnectorBlock",
                           "Motor_Left", "Motor_Right", "Caster")
MODEL_VARIANTS = {"base": BASE_PARTS, "full": FULL_PARTS}


def validate_bbox(bbox):
    """Return the lower and upper bounds as lists of floats."""
    if not isinstance(bbox, dict):
        raise ValueError("bbox must be an object")
    bounds = []
    for key in ("min_m", "max_m"):
        if key not in bbox:
            raise ValueError(f"bbox is missing {key}")
        values = bbox[key]
        if not isinstance(values, list) or len(values) != 3:
            raise ValueError(f"{key} must be a list of three numbers")
        if any(type(value) not in (int, float) for value in values):
            raise ValueError(f"{key} must contain only numbers")
        try:
            coordinates = [float(value) for value in values]
        except OverflowError as exc:
            raise ValueError(f"{key} must contain only finite numbers") from exc
        if not all(math.isfinite(value) for value in coordinates):
            raise ValueError(f"{key} must contain only finite numbers")
        bounds.append(coordinates)
    for axis, (lower, upper) in enumerate(zip(bbox["min_m"], bbox["max_m"])):
        if lower > upper:
            raise ValueError(f"min_m exceeds max_m on axis {axis}")
    return bounds[0], bounds[1]


def load_reference_bbox(path=None):
    """Load and validate the recorded reference bbox, or the supplied file."""
    if path is None:
        path = Path(__file__).with_name("reference_bbox.json")
    with open(path, encoding="utf-8") as f:
        lower, upper = validate_bbox(json.load(f))
    return {"min_m": lower, "max_m": upper}


def check_reference_stats(stats, reference, mask_hashes=None, frame_index=None):
    """Return the first reference-mask stats mismatch, or None."""
    if not isinstance(stats, dict):
        return "photo mask stats must be an object"
    expected_fields = [
        ("bbox_source", "reference"),
        ("bbox_min_m", reference["min_m"]),
        ("bbox_max_m", reference["max_m"]),
        ("margin_mm", 20.0),
    ]
    if frame_index is not None:
        expected_fields.append(("frame_index", frame_index))
    if mask_hashes is not None:
        for key in ("photo_mask_sha256", "valid_mask_sha256"):
            if key not in mask_hashes:
                return f"expected mask hashes are missing {key}"
            expected_fields.append((key, mask_hashes[key]))
    for key, expected in expected_fields:
        if key not in stats:
            return f"photo mask stats are missing {key}"
        if stats[key] != expected:
            return f"{key} must be {expected!r}, got {stats[key]!r}"
    return None


def quantize_level(v):
    """Nearest ID_LEVELS value; a value on a midpoint goes to the upper level."""
    for lo, hi in zip(ID_LEVELS, ID_LEVELS[1:]):
        if v < (lo + hi) / 2:
            return lo
    return ID_LEVELS[-1]


def decode_id_color(r, g, b):
    """Part name whose ID colour equals the quantized (r, g, b), else None."""
    key = (quantize_level(r), quantize_level(g), quantize_level(b))
    for name, color in PART_ID_COLORS.items():
        if color == key:
            return name
    return None


def sector_label(azimuth_deg):
    """8-wind sector of a robot-frame azimuth (deg, +X = front, +Y = left)."""
    az = azimuth_deg % 360.0
    return SECTOR_NAMES[int((az + 22.5) // 45) % 8]


def view_geometry(position_robot_m, rot_robot):
    """Distance / azimuth / elevation / look-angle for a robot-frame pose."""
    x, y, z = position_robot_m
    dist = math.sqrt(x * x + y * y + z * z)
    azimuth = math.degrees(math.atan2(y, x))
    elevation = math.degrees(math.asin(z / dist)) if dist > 0 else 0.0
    # camera looks along its -Z axis; angle between look dir and the
    # direction from the camera to the robot origin
    look = tuple(-rot_robot[i][2] for i in range(3))
    to_origin = tuple(-c / dist for c in position_robot_m) if dist > 0 else look
    cosang = max(-1.0, min(1.0, sum(look[i] * to_origin[i] for i in range(3))))
    return {
        "distance_m": dist,
        "azimuth_deg": azimuth,
        "elevation_deg": elevation,
        "look_angle_deg": math.degrees(math.acos(cosang)),
        "sector": sector_label(azimuth),
    }


def select_views(candidates, count):
    """Greedy farthest-azimuth selection over candidate view dicts.

    Each candidate must carry azimuth_deg / elevation_deg / distance_m.
    Seed: the candidate closest to the median distance and a 30-degree
    elevation.  Then repeatedly add the candidate whose azimuth is
    farthest (circularly) from every already-chosen azimuth; ties are
    broken by elevation distance from the chosen set.  Deterministic.
    """
    if count < 1:
        raise ValueError("view count must be positive")
    if len(candidates) < count:
        raise ValueError("not enough candidate frames")

    def az_sep(a, b):
        d = abs(a - b) % 360.0
        return min(d, 360.0 - d)

    ordered = sorted(candidates, key=lambda c: c["frame_index"])
    dists = sorted(c["distance_m"] for c in ordered)
    median_d = dists[len(dists) // 2]
    seed = min(ordered, key=lambda c: (abs(c["distance_m"] - median_d)
                                       + abs(c["elevation_deg"] - 30.0),
                                       c["frame_index"]))
    chosen = [seed]
    pool = [c for c in ordered if c is not seed]
    while len(chosen) < count:
        def score(c):
            sep = min(az_sep(c["azimuth_deg"], k["azimuth_deg"]) for k in chosen)
            ele = min(abs(c["elevation_deg"] - k["elevation_deg"]) for k in chosen)
            return (sep, ele, -c["frame_index"])
        nxt = max(pool, key=score)
        chosen.append(nxt)
        pool.remove(nxt)
    return chosen


def grid_defects(photo_only, render_only, cols=8, rows=6):
    """Summarise two boolean grids (list of rows) into ranked grid cells.

    Returns cells sorted by total mismatch pixels, each with its cell
    coordinates, a human location label, and both mismatch counts.
    """
    h = len(photo_only)
    w = len(photo_only[0]) if h else 0
    cells = []
    for r in range(rows):
        for c in range(cols):
            y0, y1 = r * h // rows, (r + 1) * h // rows
            x0, x1 = c * w // cols, (c + 1) * w // cols
            po = sum(sum(row[x0:x1]) for row in photo_only[y0:y1])
            ro = sum(sum(row[x0:x1]) for row in render_only[y0:y1])
            if po + ro == 0:
                continue
            vert = ("upper" if r < rows / 3 else
                    "lower" if r >= 2 * rows / 3 else "middle")
            horiz = ("left" if c < cols / 3 else
                     "right" if c >= 2 * cols / 3 else "centre")
            cells.append({
                "cell": [r, c],
                "location": f"{vert}-{horiz}",
                "photo_only_px": int(po),
                "render_only_px": int(ro),
                "mismatch_px": int(po + ro),
            })
    cells.sort(key=lambda d: (-d["mismatch_px"], d["cell"]))
    return cells


def render_only_stats(part_counts):
    """Per-part render-only pixel counts and their frame-total share.

    part_counts maps part name to (visible_px, overlap_px), where
    overlap_px = |photo & visible_part|.  Returns a dict with
    render_only_px = visible_px - overlap_px and render_only_share =
    render_only_px / sum(render_only_px), rounded to 4 decimals (0.0
    for every part when the frame total is 0).
    """
    render_only = {name: int(visible) - int(overlap)
                   for name, (visible, overlap) in part_counts.items()}
    total = sum(render_only.values())
    return {
        name: {
            "render_only_px": n,
            "render_only_share": round(n / total, 4) if total else 0.0,
        }
        for name, n in render_only.items()
    }


def mask_stats(mask):
    """Pixel count, centroid (x, y) and bbox of a boolean grid."""
    h = len(mask)
    w = len(mask[0]) if h else 0
    n = sx = sy = 0
    x0, y0, x1, y1 = w, h, -1, -1
    for y in range(h):
        for x in range(w):
            if mask[y][x]:
                n += 1
                sx += x
                sy += y
                x0, x1 = min(x0, x), max(x1, x)
                y0, y1 = min(y0, y), max(y1, y)
    if n == 0:
        return {"px": 0, "centroid": None, "bbox": None}
    return {"px": n, "centroid": [sx / n, sy / n], "bbox": [x0, y0, x1, y1]}


def pixel_aspect_ratio(fx, fy):
    """Blender pixel_aspect_y / pixel_aspect_x reproducing (fx, fy).

    With a horizontal-fit camera and square pixels the render has an
    effective fy == fx.  Scaling the vertical pixel aspect by fx/fy
    makes the effective vertical focal length match the photo's.
    """
    return fx / fy


def min_azimuth_separation(views):
    """Smallest pairwise circular azimuth separation (deg) of views."""
    seps = []
    for i in range(len(views)):
        for j in range(i + 1, len(views)):
            d = abs(views[i]["azimuth_deg"] - views[j]["azimuth_deg"]) % 360.0
            seps.append(min(d, 360.0 - d))
    return min(seps) if seps else None
