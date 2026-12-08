"""ARKit world <-> robot frame alignment for Capture A (M17-08).

The alignment is the one recorded by M16-01 in
``docs/m16-01-results/result.json`` (``frame.origin_world_m`` and
``frame.axes_world``).  It was derived in M14-01 from reconstruction
primitives of Capture A (tire centres, axle axis, plate plane) fitted on
the metricized COLMAP cloud, which lives in Capture A's ARKit world
(M11: COLMAP geometry moved into the ARKit world by a Sim(3) fitted on
camera trajectories only).  M16-01 then expressed that robot frame with
+Z signed toward world up (a 180-degree rotation about X of the raw
M14-01 frame when needed); with that sign convention its axes coincide
with the maintained model frame of ``scripts/m17_model/``:

- origin: midpoint of the axle centre line (== midpoint of tire centres)
- +X: plate long direction, longer (front) end positive
- +Y: axle direction, robot's left (Tire_Left side)
- +Z: up (axle -> plate top)

``axes_world[i]`` is robot axis ``i`` expressed in ARKit world
coordinates (metres), i.e. the rows of the world->robot rotation.
Pure stdlib: usable from host Python and from Blender's Python.
"""
import json
import math
import os


def load_alignment(path):
    """Load origin + axes from an M16-01-style result JSON."""
    with open(path) as f:
        frame = json.load(f)["frame"]
    origin = tuple(float(v) for v in frame["origin_world_m"])
    axes = tuple(tuple(float(v) for v in row) for row in frame["axes_world"])
    if len(origin) != 3 or len(axes) != 3 or any(len(r) != 3 for r in axes):
        raise ValueError("alignment frame must be 3D")
    flat = list(origin) + [v for row in axes for v in row]
    if not all(math.isfinite(v) for v in flat):
        raise ValueError("alignment values must be finite")
    for row in axes:
        if abs(math.sqrt(sum(v * v for v in row)) - 1.0) > 1e-6:
            raise ValueError("alignment axes must be unit vectors")
    for i in range(3):
        for j in range(i + 1, 3):
            if abs(sum(axes[i][k] * axes[j][k] for k in range(3))) > 1e-6:
                raise ValueError("alignment axes must be orthogonal")
    det = sum(axes[0][k] * (axes[1][(k + 1) % 3] * axes[2][(k + 2) % 3]
                            - axes[1][(k + 2) % 3] * axes[2][(k + 1) % 3])
              for k in range(3))
    if abs(det - 1.0) > 1e-4:
        raise ValueError("alignment axes must form a right-handed basis")
    return {"origin_world_m": origin, "axes_world": axes}


def default_alignment_path(repo_root):
    return os.path.join(repo_root, "docs", "m16-01-results", "result.json")


def world_to_robot(p, alignment):
    """ARKit world point (m) -> robot frame point (m)."""
    o = alignment["origin_world_m"]
    d = (p[0] - o[0], p[1] - o[1], p[2] - o[2])
    return tuple(sum(d[k] * axis[k] for k in range(3))
                 for axis in alignment["axes_world"])


def robot_to_world(p, alignment):
    """Robot frame point (m) -> ARKit world point (m)."""
    o = alignment["origin_world_m"]
    axes = alignment["axes_world"]
    return tuple(o[k] + sum(p[i] * axes[i][k] for i in range(3))
                 for k in range(3))


def mat_vec(m, v):
    return tuple(sum(m[i][k] * v[k] for k in range(3)) for i in range(3))


def mat_mul(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3))
                       for j in range(3)) for i in range(3))


def camera_pose_robot(frame, alignment):
    """Camera pose of one rrcapture frame, expressed in the robot frame.

    Returns (position_m, rotation) where rotation maps ARKit camera
    coordinates to robot coordinates (its columns are the camera axes
    in the robot frame).  ARKit camera: +X right, +Y up, looks along
    -Z -- the same convention as a Blender camera.
    """
    t = frame["camera_transform"]
    pos_world = (t[0][3], t[1][3], t[2][3])
    rot_world = tuple(tuple(t[i][j] for j in range(3)) for i in range(3))
    axes = alignment["axes_world"]
    rot_robot = mat_mul(axes, rot_world)
    return world_to_robot(pos_world, alignment), rot_robot


def scale_intrinsics(intrinsics, rgb_size, out_size):
    """Scale RGB-pixel intrinsics to another image size (same FOV)."""
    sx = out_size[0] / rgb_size[0]
    sy = out_size[1] / rgb_size[1]
    return ((intrinsics[0][0] * sx, intrinsics[0][2] * sx),
            (intrinsics[1][1] * sy, intrinsics[1][2] * sy))


def unproject_depth_pixel(u, v, depth_m, fx, fy, cx, cy):
    """Depth pixel -> ARKit camera-space point (repo convention).

    Same convention as scripts/rrcapture_to_pointcloud.py: pixel centres
    at (u + 0.5, v + 0.5); camera point is (x, -y, -depth).
    """
    x = ((u + 0.5) - cx) / fx * depth_m
    y = ((v + 0.5) - cy) / fy * depth_m
    return (x, -y, -depth_m)


def transform_apply(rot, trans, p):
    r = mat_vec(rot, p)
    return (r[0] + trans[0], r[1] + trans[1], r[2] + trans[2])
