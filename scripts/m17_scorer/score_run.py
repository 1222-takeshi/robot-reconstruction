#!/usr/bin/env python3
"""Scorer for one PoC run dir. Usage: score_run.py <run_dir> <out_json>
Runs the arm's build_model.py from scratch (base + 2 perturbations),
geometry-checks the base OBJ, and evaluates the deterministic gate.
Reference values: input table + blind set (scorer-only; this script is
never placed in an arm workspace)."""
import json, os, re, shutil, subprocess, sys, tempfile

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

import score_logic

BLENDER = os.path.expanduser("~/rr185-run/run-blender.sh")
GATE_CHECK = os.path.join(SCRIPT_DIR, "gate_check.py")

REFS = {  # mm; input table (handout) + blind set (scorer-only)
    "tire_diameter_mm": 67.2, "tire_width_mm": 24.6, "overall_width_mm": 151.8,
    "plate_width_mm": 99.3, "plate_length_mm": 206.3,
    "plate_end_to_tire_rear_mm": 44.3, "plate_end_to_tire_front_mm": 94.3,
    "hub_face_spacing_mm": 151.0,
    "hub_diameter_mm": 52.0, "plate_top_above_axle_mm": 13.2,
    "tire_centre_spacing_mm": 127.2,
}
# Rubric v2: there is no blind set. Hub diameter and plate-top height
# are ordinary input dimensions; tire centre spacing is a consistency
# check (implied by the overall-width and tire-width inputs), reported
# but not part of the gate 3 predicate.
CONSISTENCY = {"tire_centre_spacing_mm"}

def run_blender(script, outdir, extra):
    cmd = [BLENDER, "--background", "--python-exit-code", "1", "--python", script,
           "--", "--out-dir", outdir] + extra
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    m = re.search(r"EXTRACTED_JSON:\s*(\{.*\})", p.stdout)
    dims = json.loads(m.group(1)) if m else None
    return p.returncode, dims, (p.stdout + p.stderr)[-1500:]

def main():
    run_dir, out_json = sys.argv[1], sys.argv[2]
    src = os.path.join(run_dir, "build_model.py")
    res = {"run_dir": run_dir, "gate": {}, "dims": {}}
    if not os.path.isfile(src):
        res["gate"] = {"pass": False, "reason": "build_model.py missing"}
        json.dump(res, open(out_json, "w"), indent=1); return
    work = tempfile.mkdtemp(prefix="gate-")
    script = os.path.join(work, "build_model.py")
    shutil.copy(src, script)

    rc, base, log = run_blender(script, os.path.join(work, "base"), [])
    res["base_rc"] = rc; res["base_dims"] = base
    res["gate"]["1_rerun_clean"] = (rc == 0 and base is not None)
    if base is None:
        res["base_log_tail"] = log
        res["gate"]["pass"] = False
        json.dump(res, open(out_json, "w"), indent=1); return

    # Gate 3: critical dimensions within composite band
    dim_results = {}
    for k, ref in REFS.items():
        v = base.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            v = None
        ok = v is not None and abs(v - ref) <= score_logic.band(ref)
        dim_results[k] = {"ref": ref, "value": v,
                          "err": (v - ref) if v is not None else None,
                          "consistency": k in CONSISTENCY, "pass": bool(ok)}
    res["dims"] = dim_results
    res["gate"]["3_critical_dims"] = all(
        d["pass"] for k, d in dim_results.items() if k not in CONSISTENCY)

    # Gate 2: rubric v2 no longer re-checks gates 4/5 on perturbed models.
    pert = {}
    for name, args in [
        ("plate_length+10", ["--plate-length-mm", "216.3"]),
        ("tire_diameter+4", ["--tire-diameter-mm", "71.2"]),
    ]:
        rc2, dims2, log2 = run_blender(script, os.path.join(work, name.replace("+", "p")), args)
        expected, details = score_logic.perturbation_expected_check(
            name, base, dims2 if dims2 is not None else {},
        )
        pert[name] = {"ok": rc2 == 0 and expected, "rc": rc2, "details": details}
    res["perturbations"] = pert
    res["gate"]["2_perturbation"] = all(p["ok"] for p in pert.values())

    # Gate 4/5: geometry check on base OBJ
    obj = os.path.join(work, "base", "model.obj")
    res["gate"]["6_obj_export"] = False
    if os.path.isfile(obj):
        with open(obj, encoding="utf-8", errors="replace") as obj_file:
            export = score_logic.export_checks(obj_file.read())
        res["obj_export"] = export
        res["gate"]["6_obj_export"] = export["unit_ok"] and export["objects_ok"]

        p = subprocess.run([BLENDER, "--background", "--python", GATE_CHECK, "--", "--obj", obj],
                           capture_output=True, text=True, timeout=600)
        m = re.search(r"GATE_JSON:\s*(\{.*\})", p.stdout)
        if m:
            g = json.loads(m.group(1))
            res["geometry"] = g
            objs = g["objects"]
            need = ["BasePlate", "Tire_Left", "Tire_Right", "Axle"]
            present = all(any(n.startswith(x) for n in objs) for x in need)
            res["gate"]["5_parts_present"] = present
            valid = True
            for n, s in objs.items():
                if s["nonmanifold_edges"] > 0 or s["degenerate_faces"] > 0 or s["volume_m3"] <= 0:
                    valid = False
            res["gate"]["4_valid_geometry"] = valid
            # Interpenetration (gate 5b): any overlapping pair fails
            # except the axle-tire coaxial joint (assessed via 5c).
            # Name matching tolerates Blender suffixes; tire-tire and
            # extra-object overlaps count as interpenetration.
            interpen_fail, offending = score_logic.interpenetration_fail(g["pairs"])
            res["interpenetration_pairs"] = offending
            res["gate"]["5_no_interpenetration"] = not interpen_fail
            centres = {name: stats.get("centre_mm") for name, stats in objs.items()}
            coaxial, details = score_logic.coaxial_check(centres)
            res["gate"]["5_axle_coaxial"] = coaxial
            res["coaxial_details"] = details
    res["gate"]["pass"] = all(res["gate"].get(k) for k in
        ["1_rerun_clean", "2_perturbation", "3_critical_dims", "4_valid_geometry",
         "5_parts_present", "5_no_interpenetration", "5_axle_coaxial", "6_obj_export"])
    json.dump(res, open(out_json, "w"), indent=1)

if __name__ == "__main__":
    main()
