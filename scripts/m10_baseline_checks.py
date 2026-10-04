#!/usr/bin/env python3
"""M10-02 pre-run checks: frozen-ROI validation renders and convention smoke.

`roi` renders the FROZEN ROI over a sparse native LiDAR sample (validation
only; the ROI is never modified). `smoke` fuses a few frames with the
precommitted TSDF parameters and checks them against the M9-validated L0
back-projection of the same frames. Outputs go to git-ignored results/.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import m10_baseline as baseline
from scripts import m10_common as common


def roi_validation(dataset: Path, key: str, out_dir: Path) -> dict:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    capture, frames = baseline.load_capture(dataset, key)
    roi = capture["roi"]
    params = baseline.load_baseline_config()["l0_raw"]
    cloud, _ = baseline.l0_points(dataset, frames[::5], params)
    points = cloud["xyz"].astype(np.float64)
    rng = np.random.default_rng(20261004)
    sample = points[np.sort(rng.choice(len(points), min(len(points), 300000), False))]
    inside, robot = common.roi_masks(sample, roi)
    cx, cz, r = roi["axis_xz_m"][0], roi["axis_xz_m"][1], roi["radius_m"]
    support = roi["support_y_m"]
    y_low, y_high = support - roi["below_support_m"], support + roi["above_support_m"]
    radial = np.hypot(sample[:, 0] - cx, sample[:, 2] - cz)
    band_height = (sample[:, 1] > support + roi["support_exclusion_m"]) & (
        sample[:, 1] < support + 0.2
    )
    out_dir.mkdir(parents=True, exist_ok=False)
    near = radial < 0.6
    fig, axes = plt.subplots(1, 3, figsize=(18, 6), dpi=100)
    ax = axes[0]
    ax.scatter(sample[near, 0], sample[near, 2], s=0.2, c=sample[near, 1], linewidths=0)
    theta = np.linspace(0, 2 * np.pi, 200)
    ax.plot(cx + r * np.sin(theta), cz + r * np.cos(theta), "r-")
    ax.set(aspect="equal", ylim=(cz + 0.6, cz - 0.6), title=f"{key} top (ROI red)")
    for ax, (a, name) in zip(axes[1:], ((0, "x"), (2, "z")), strict=True):
        ax.scatter(sample[near, a], sample[near, 1], s=0.2, c="k", linewidths=0)
        center = cx if a == 0 else cz
        ax.axvline(center - r, color="r")
        ax.axvline(center + r, color="r")
        for level, style in ((y_low, "r--"), (y_high, "r--"), (support, "b-")):
            ax.axhline(level, color=style[0], linestyle=style[1:])
        ax.set(aspect="equal", title=f"{key} side ({name}-y), support blue")
    fig.savefig(out_dir / "roi_validation.png", metadata={"Software": None})
    plt.close(fig)
    summary = {
        "capture": key,
        "code_commit": baseline.git_state()[0],
        "sample_points": len(sample),
        "roi_fraction": round(float(inside.mean()), 6),
        "robot_band_fraction": round(float(robot.mean()), 6),
        "band_points_radius_m_p50_p95_p99": [
            round(float(np.percentile(radial[band_height & near], q)), 4)
            for q in (50, 95, 99)
        ],
        "robot_band_radius_m_p99_p999": [
            round(float(np.percentile(radial[robot], q)), 4) for q in (99, 99.9)
        ],
        "points_within_2cm_outside_radius_in_band": int(
            (band_height & (radial > r) & (radial <= r + 0.02)).sum()
        ),
    }
    (out_dir / "roi_validation.json").write_text(common.dump_json(summary))
    return summary


def smoke(dataset: Path, key: str, out_dir: Path) -> dict:
    import open3d as o3d

    config = baseline.load_baseline_config()
    capture, frames = baseline.load_capture(dataset, key)
    small = capture["view_selection"]["tiers"]["small"]["frame_indices"][:5]
    records = [frames[i] for i in small]
    mesh = baseline.tsdf_mesh(dataset, records, config["l1_tsdf"])
    cloud, _ = baseline.l0_points(dataset, records, config["l0_raw"])
    roi = capture["roi"]
    points = cloud["xyz"].astype(np.float64)
    inside, _ = common.roi_masks(points, roi)
    target = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(mesh["vertices"]))
    source = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(points[inside]))
    distance = np.asarray(source.compute_point_cloud_distance(target))
    tri = mesh["vertices"][mesh["faces"]]
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    centre = tri.mean(axis=1)
    support = (np.abs(centre[:, 1] - roi["support_y_m"]) < 0.01) & common.roi_masks(
        centre, roi
    )[0]
    # signed: Open3D TSDF triangles face the observing cameras, so an upward
    # support surface seen from above must give a mean normal close to +Y.
    mean = normal[support].sum(axis=0)
    angle = float(np.degrees(np.arccos(mean[1] / np.linalg.norm(mean))))
    mesh_inside, _ = common.roi_masks(mesh["vertices"], roi)
    extent = np.ptp(mesh["vertices"][mesh_inside], axis=0)
    result = {
        "capture": key,
        "code_commit": baseline.git_state()[0],
        "frames": small,
        "l0_roi_points": int(inside.sum()),
        "mesh_vertices": len(mesh["vertices"]),
        "median_l0_to_mesh_m": round(float(np.median(distance)), 6),
        "support_normal_angle_from_plus_y_deg": round(angle, 3),
        "support_triangles": int(support.sum()),
        "roi_mesh_extent_m": [round(float(v), 4) for v in extent],
    }
    result["pass"] = bool(
        result["median_l0_to_mesh_m"] <= 0.01
        and support.sum() > 0
        and angle <= 10
        and np.all(extent < 0.5)
        and np.all(extent > 0.01)
    )
    out_dir.mkdir(parents=True, exist_ok=False)
    (out_dir / "smoke.json").write_text(common.dump_json(result))
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=("roi", "smoke"))
    parser.add_argument("--capture", required=True, choices=("capture-a", "capture-b"))
    parser.add_argument("--datasets", type=Path, default=Path("results/m10/datasets"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    dataset = args.datasets / args.capture
    try:
        if args.check == "roi":
            result = roi_validation(dataset, args.capture, args.out)
        else:
            result = smoke(dataset, args.capture, args.out)
    except (OSError, KeyError, ValueError) as error:
        print(f"m10_baseline_checks: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0 if result.get("pass", True) else 2


if __name__ == "__main__":
    raise SystemExit(main())
