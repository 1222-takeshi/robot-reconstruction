#!/usr/bin/env python3
"""List Capture A frames with ARKit poses in the robot frame; select views.

Reads a .rrcapture package (frames.jsonl) and the recorded M16-01
alignment, expresses every camera pose in the robot frame of
scripts/m17_model/, and (with --select N) deterministically picks N
views from clearly different directions by pose geometry alone.

Selection criteria (recorded in the output): tracking state normal,
camera 0.20-0.70 m from the robot origin, elevation 5-70 degrees,
look angle to the robot origin <= 25 degrees; then greedy
farthest-azimuth selection (see compare_logic.select_views).

Usage:
  list_frames.py --package <pkg.rrcapture> --repo-root <repo> \
      [--select 3] [--out selection.json] [--list]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import alignment as al
import compare_logic as cl

CANDIDATE_RULES = {
    "tracking_state": "normal",
    "distance_m": [0.20, 0.70],
    "elevation_deg": [5.0, 70.0],
    "look_angle_deg_max": 25.0,
}


def load_frames(package):
    with open(os.path.join(package, "frames.jsonl")) as f:
        return [json.loads(line) for line in f if line.strip()]


def describe_frames(frames, align):
    out = []
    for fr in frames:
        pos, rot = al.camera_pose_robot(fr, align)
        geo = cl.view_geometry(pos, rot)
        out.append({
            "frame_index": fr["frame_index"],
            "tracking_state": fr["tracking"]["state"],
            "camera_position_robot_m": [round(v, 6) for v in pos],
            "camera_rotation_robot": [[round(v, 6) for v in row] for row in rot],
            "camera_intrinsics": fr["camera_intrinsics"],
            "rgb_size": [fr["rgb"]["width"], fr["rgb"]["height"]],
            "depth_size": [fr["depth_smoothed"]["width"],
                           fr["depth_smoothed"]["height"]],
            **{k: (round(v, 3) if isinstance(v, float) else v)
               for k, v in geo.items()},
        })
    return out


def is_candidate(d):
    r = CANDIDATE_RULES
    return (d["tracking_state"] == r["tracking_state"]
            and r["distance_m"][0] <= d["distance_m"] <= r["distance_m"][1]
            and r["elevation_deg"][0] <= d["elevation_deg"] <= r["elevation_deg"][1]
            and d["look_angle_deg"] <= r["look_angle_deg_max"])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--package", required=True)
    ap.add_argument("--repo-root", required=True)
    ap.add_argument("--alignment", default=None,
                    help="default: <repo-root>/docs/m16-01-results/result.json")
    ap.add_argument("--select", type=int, default=0)
    ap.add_argument("--out", default=None)
    ap.add_argument("--list", action="store_true",
                    help="print every frame's view geometry")
    args = ap.parse_args()

    align = al.load_alignment(args.alignment or al.default_alignment_path(args.repo_root))
    described = describe_frames(load_frames(args.package), align)
    if args.list:
        for d in described:
            print(f"frame {d['frame_index']:4d} {d['tracking_state']:8s} "
                  f"dist {d['distance_m']:.3f} m  az {d['azimuth_deg']:7.1f}  "
                  f"el {d['elevation_deg']:5.1f}  look {d['look_angle_deg']:5.1f}  "
                  f"{d['sector']}")
    result = {"package": os.path.basename(os.path.abspath(args.package)),
              "frames_total": len(described)}
    if args.select:
        cands = [d for d in described if is_candidate(d)]
        chosen = cl.select_views(cands, args.select)
        for d in chosen:
            d["selection_rationale"] = (
                f"sector {d['sector']} (azimuth {d['azimuth_deg']:.0f} deg), "
                f"elevation {d['elevation_deg']:.0f} deg, "
                f"distance {d['distance_m']:.2f} m; greedy farthest-azimuth "
                f"pick over {len(cands)} candidates")
        result.update({
            "candidate_rules": CANDIDATE_RULES,
            "candidates": len(cands),
            "achieved_min_azimuth_sep_deg": round(
                cl.min_azimuth_separation(chosen), 2),
            "selected": chosen,
        })
        print(f"{len(described)} frames, {len(cands)} candidates, "
              f"selected: " + ", ".join(
                  f"#{d['frame_index']} ({d['sector']}, az {d['azimuth_deg']:.0f}, "
                  f"el {d['elevation_deg']:.0f})" for d in chosen))
    if args.out:
        with open(args.out, "w") as f:
            json.dump(result, f, indent=1)
        print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
