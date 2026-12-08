"""Pure-stdlib logic shared by the M17-08 comparison tools and tests."""
import math

SECTOR_NAMES = ("front", "front-left", "left", "rear-left",
                "rear", "rear-right", "right", "front-right")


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
