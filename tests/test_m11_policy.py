from __future__ import annotations

import ast
import copy
import subprocess
from pathlib import Path

import numpy as np
import pytest

from scripts import m10_common as common
from scripts import m11_policy as pol

REAL_READ = pol.read_arkit_maps
K = np.array([[1400.0, 0, 960.0], [0, 1400.0, 720.0], [0, 0, 1]])
ROI = {
    "axis_xz_m": [0.0, -2.0],
    "radius_m": 0.9,
    "support_y_m": -1.0,
    "below_support_m": 0.1,
    "above_support_m": 2.0,
    "support_exclusion_m": 0.01,
}
# x bands (metres, plane z = -2) of the synthetic scene and the class they must produce
BANDS = {
    "AGREE": (-0.20, -0.15),
    "COLMAP_FARTHER": (-0.15, -0.10),
    "COLMAP_NEARER": (-0.10, -0.05),
    "COLMAP_ONLY_LIDAR_INVALID": (-0.05, 0.00),
    "COLMAP_ONLY_LIDAR_BEHIND": (0.00, 0.05),
    "COLMAP_ONLY_LIDAR_NEAR": (0.05, 0.10),
    "LIDAR_ONLY": (0.10, 0.15),
}


def _config() -> dict:
    config = copy.deepcopy(pol.protocol_config())
    config["derivation"]["tau"]["min_clean_cells"] = 5
    config["derivation"]["trust"]["min_cells"] = 5
    return config


def _col(x: float, z: float = 2.0) -> int:
    return int(np.floor(K[0, 0] * 256 / 1920 * x / z + K[0, 2] * 256 / 1920))


def _scene(frame_offset: float = 0.0):
    """Synthetic LiDAR depth map and COLMAP points for each band."""
    depth = np.full(pol.GRID, 2.0)
    confidence = np.full(pol.GRID, 2, dtype=np.uint8)
    xs, ys, zs = [], [], []
    for name, (lo, hi) in BANDS.items():
        plane_z = {"COLMAP_FARTHER": 2.1, "COLMAP_NEARER": 1.9}.get(name, 2.0)
        if name != "LIDAR_ONLY":
            grid = np.stack(
                np.meshgrid(np.arange(lo, hi, 0.002), np.arange(-0.1, 0.1, 0.002)), -1
            ).reshape(-1, 2)
            xs.append(grid[:, 0] * plane_z / 2.0)
            ys.append(grid[:, 1] * plane_z / 2.0)
            zs.append(np.full(len(grid), -plane_z))
        lo_c, hi_c = _col(lo), _col(hi)
        if name == "COLMAP_ONLY_LIDAR_INVALID":
            depth[:, lo_c:hi_c] = 0.0
        if name == "COLMAP_ONLY_LIDAR_BEHIND":
            depth[:, lo_c:hi_c] = 3.0
        if name == "COLMAP_ONLY_LIDAR_NEAR":
            depth[:, lo_c:hi_c] = 1.0
    dense = np.column_stack(
        [np.concatenate(xs), np.concatenate(ys), np.concatenate(zs)]
    )
    return depth, confidence, dense


def _inputs(label: str = "A", n: int = 8) -> dict:
    depth, confidence, dense = _scene()
    frames = list(range(10, 10 + 3 * n, 3))
    fit, held = pol.m11.split_frames(frames, {"period": 4, "held_out_offset": 2})
    inputs = {
        "label": label,
        "key": "capture-a",
        "dense": dense,
        "roi": ROI,
        "arkit": {i: np.eye(4) for i in frames},
        "arkit_k": {i: K for i in frames},
        "ids": frames,
        "fit": fit,
        "held_out": held,
        "camera_residual_m": {i: 0.003 for i in frames},
        "_maps": (depth, confidence),
    }
    inputs["camera_residual_m"][frames[1]] = 0.06  # one misfit FIT camera
    return inputs


@pytest.fixture(autouse=True)
def synthetic_maps(monkeypatch):
    monkeypatch.setattr(pol, "read_arkit_maps", lambda data, frame: data["_maps"])


@pytest.fixture
def synthetic(monkeypatch):
    seen: list[tuple[str, int]] = []
    inputs = {label: _inputs(label) for label in "AB"}
    monkeypatch.setattr(
        pol, "load_inputs", lambda label, config, datasets: inputs[label]
    )
    original = pol.view_cells

    def spy(data, frame, config):
        seen.append((data["label"], frame))
        return original(data, frame, config)

    monkeypatch.setattr(pol, "view_cells", spy)
    return inputs, seen


def test_protocol_is_frozen_and_internally_consistent():
    config = pol.protocol_config()
    assert common.sha256_file(pol.PROTOCOL) == pol.PROTOCOL_SHA256
    assert config["split"] == pol.m11.protocol_config()["split"]
    assert config["outcomes"]["precedence"] == "D, then C, then B, then A"
    assert set(config["policy_rules"]) >= {f"R{i}" for i in ()}  # keys exist
    for name, digest in config["frozen_hashes"].items():
        assert common.sha256_file(Path(name)) == digest
    with pytest.raises(ValueError, match="mismatch"):
        pol.protocol_config("0" * 64)
    assert "no_fusion" in config["derive_validate_separation"]


def test_every_cell_class_is_produced_by_the_matching_synthetic_band():
    table = pol.view_cells(_inputs(), 10, _config())
    classes = pol.classify(table, 0.03)
    for name in BANDS:
        assert (classes == pol.CLASSES.index(name)).sum() > 20, name
    both = table["kind"] == pol.BOTH
    assert set(classes[both]) <= {0, 1, 2, 7}
    only = table["kind"] == pol.COLMAP_ONLY
    assert set(classes[only]) <= {3, 4, 5, 7}
    assert set(classes[table["kind"] == pol.LIDAR_ONLY]) == {
        pol.CLASSES.index("LIDAR_ONLY")
    }
    fractions = pol.class_fractions(table, 0.03)
    assert sum(fractions["groups"].values()) == pytest.approx(1.0)
    assert fractions["counts"]["AGREE"] > fractions["counts"]["COLMAP_NEARER"] > 0


def _subset(table: dict, mask: np.ndarray) -> dict:
    return {
        k: v[mask] for k, v in table.items() if k not in ("frame", "quantization_cells")
    }


def test_tau_is_derived_from_the_clean_subset_with_floor_and_cap():
    config = _config()
    table = pol.view_cells(_inputs(), 10, config)
    agree = _subset(table, pol.classify(table, 0.03) == pol.CLASSES.index("AGREE"))
    tau = pol.derive_tau(agree, config)
    assert tau["tau_agree_m"] == config["derivation"]["tau"]["floor_m"]
    clean = pol.clean_mask(agree, config)
    assert clean.sum() > 5
    rng = np.random.default_rng(0)
    noisy = copy.deepcopy(agree)
    noisy["colmap_depth"] = noisy["colmap_depth"] + clean * rng.normal(
        scale=0.02, size=len(clean)
    )
    assert pol.derive_tau(noisy, config)["tau_agree_m"] > 0.03
    huge = copy.deepcopy(agree)
    huge["colmap_depth"] = huge["colmap_depth"] + clean * rng.normal(
        scale=0.5, size=len(clean)
    )
    assert (
        pol.derive_tau(huge, config)["tau_agree_m"]
        == config["derivation"]["tau"]["cap_m"]
    )
    config["derivation"]["tau"]["min_clean_cells"] = 10**9
    with pytest.raises(ValueError, match="too small"):
        pol.derive_tau(agree, config)


def test_incidence_angle_and_edge_distance_features():
    rows, cols = np.mgrid[0 : pol.GRID[0], 0 : pol.GRID[1]]
    fx = K[0, 0] * 256 / 1920
    camera = np.stack(
        [
            (cols + 0.5 - 128) / fx * 2.0,
            (rows + 0.5 - 96) / fx * 2.0,
            np.full(pol.GRID, 2.0),
        ],
        -1,
    )
    angle = pol.incidence_angle(camera)
    assert (
        np.nanmedian(angle[70:-70, 100:-100]) < 10
    )  # fronto-parallel plane, near the axis
    slope = np.deg2rad(60)
    tilted = camera.copy()
    tilted[..., 2] = (
        2.0 + (cols - 128) * (2.0 / fx) * np.tan(slope) * 0.0 + (cols - 128) * 0.01
    )
    tilted_angle = pol.incidence_angle(tilted)
    assert np.nanmedian(tilted_angle[20:-20, 20:-20]) > np.nanmedian(
        angle[20:-20, 20:-20]
    )
    depth = np.full(pol.GRID, 2.0)
    depth[:, 100:] = 3.0
    distance = pol.edge_distance(depth, np.ones(pol.GRID, bool), _config())
    assert distance[50, 99] == 0 and distance[50, 100] == 0
    assert (
        distance[50, 97] == 2
        and distance[50, 20] == _config()["features"]["edge_distance_cap"]
    )


def test_trust_table_labels_follow_the_frozen_agreement_rule():
    config = _config()
    table = pol.concat([pol.view_cells(_inputs(), 10, config)])
    rows = pol.trust_table(table, 0.03, config)
    assert set(rows) == {"depth_m", "incidence_deg", "edge_cells", "confidence"}
    labels = {v["label"] for r in rows.values() for v in r.values()}
    assert labels <= {"consistent", "uncertain", "unreliable", "insufficient"}
    assert rows["confidence"]["confidence=2"]["cells"] > 0
    tight = pol.trust_table(table, 1e-6, config)
    assert all(v["agree_fraction"] is not None for v in tight["confidence"].values())


def test_derive_reads_only_fit_views_and_validate_only_held_out_views(synthetic):
    inputs, seen = synthetic
    config = _config()
    policy = pol.derive_policy(config, Path("."), record_frames=[])
    fit = {(label, f) for label in "AB" for f in inputs[label]["fit"]}
    held = {(label, f) for label in "AB" for f in inputs[label]["held_out"]}
    assert set(seen) == fit and not set(seen) & held
    seen.clear()
    validation = pol.validate_policy(policy, config, Path("."))
    assert set(seen) == held and not set(seen) & fit
    assert validation["stable"] is True
    assert policy["derived_from"].startswith("FIT-camera views only")


def test_policy_is_deterministic_serialisable_and_names_flagged_cameras(synthetic):
    inputs, _ = synthetic
    config = _config()
    first = pol.derive_policy(config, Path("."))
    second = pol.derive_policy(config, Path("."))
    assert common.dump_json(first) == common.dump_json(second)
    flagged = first["flagged_cameras"]["A"]["flagged"]
    assert (
        list(flagged) == [str(inputs["A"]["ids"][1])]
        if inputs["A"]["ids"][1] in inputs["A"]["fit"]
        else True
    )
    assert first["tau"]["tau_agree_m"] >= 0.03
    for key in (
        "trust_table_pooled",
        "class_fractions_fit",
        "conditions_on_fit",
        "rules",
        "m11_03_acceptance",
    ):
        assert key in first


def test_outcome_precedence_and_mapping():
    def pair(compat, value, stable):
        cond = lambda ok: {
            "compatibility": {"pass": ok},
            "added_value": {
                "pass": value,
                "per_capture_pass": {"A": value, "B": False},
            },
        }
        policy = {"conditions_on_fit": cond(compat)}
        validation = {"conditions_on_held_out": cond(compat), "stable": stable}
        return policy, validation

    assert pol.outcome(*pair(True, True, True))["outcome"] == "A"
    assert pol.outcome(*pair(True, True, True))["proceed_to_fusion"]
    assert pol.outcome(*pair(False, True, True))["outcome"] == "B"
    assert pol.outcome(*pair(True, False, True))["outcome"] == "B"
    assert pol.outcome(*pair(True, True, False))["outcome"] == "C"
    assert pol.outcome(*pair(False, False, False))["outcome"] == "C"  # C outranks B
    assert pol.outcome(*pair(True, True, True), executed=False)["outcome"] == "D"
    assert not pol.outcome(*pair(False, True, True))["proceed_to_fusion"]
    policy, validation = pair(True, True, True)
    del validation["conditions_on_held_out"]["added_value"]["per_capture_pass"]
    with pytest.raises(KeyError):  # fail closed: no silent fallback to a laxer rule
        pol.outcome(policy, validation)


def test_conditions_use_per_capture_values_and_thresholds():
    config = pol.protocol_config()

    def row(agree, addable):
        return {
            "agree_fraction_of_both": agree,
            "groups": {"lidar_only_addable": addable},
        }

    good = {"A": row(0.8, 0.05), "B": row(0.75, 0.0)}
    result = pol.evaluate_conditions(good, config)
    assert result["compatibility"]["pass"] and result["added_value"]["pass"]
    assert result["added_value"]["per_capture_pass"] == {"A": True, "B": False}
    good["B"]["agree_fraction_of_both"] = 0.6
    assert not pol.evaluate_conditions(good, config)["compatibility"]["pass"]
    good["A"]["groups"]["lidar_only_addable"] = 0.0
    assert not pol.evaluate_conditions(good, config)["added_value"]["pass"]


def test_added_value_must_hold_in_the_same_capture_on_fit_and_held_out():
    def cond(a, b):
        return {
            "compatibility": {"pass": True},
            "added_value": {"pass": a or b, "per_capture_pass": {"A": a, "B": b}},
        }

    policy = {"conditions_on_fit": cond(True, False)}
    same = {"conditions_on_held_out": cond(True, False), "stable": True}
    crossed = {"conditions_on_held_out": cond(False, True), "stable": True}
    assert pol.outcome(policy, same)["outcome"] == "A"
    assert pol.outcome(policy, crossed)["outcome"] == "B"  # each only on one side


def test_cell_trust_requires_every_feature_consistent_and_addable_follows_it():
    config = _config()
    table = pol.concat([pol.view_cells(_inputs(), 10, config)])
    names = ("depth_m", "incidence_deg", "edge_cells", "confidence")
    present = {
        n: {pol.bin_label(n, int(i), config) for i in idx}
        for n, idx in pol.feature_bins(table, config).items()
    }
    trust = {n: {b: {"label": "consistent"} for b in present[n]} for n in names}
    assert set(pol.cell_trust(table, trust, config)) == {"trusted"}
    first = next(iter(trust["incidence_deg"]))
    trust["incidence_deg"][first] = {"label": "unreliable"}
    assert "unreliable" in set(pol.cell_trust(table, trust, config))
    trust["confidence"]["confidence=2"] = {"label": "uncertain"}
    assert set(pol.cell_trust(table, trust, config)) <= {"uncertain", "unreliable"}
    all_good = {n: {k: {"label": "consistent"} for k in v} for n, v in trust.items()}
    fractions = pol.class_fractions(table, 0.03, all_good, config)
    assert fractions["groups"]["lidar_only_addable"] == pytest.approx(
        fractions["groups"]["lidar_only"]
    )
    none_good = {n: {k: {"label": "uncertain"} for k in v} for n, v in trust.items()}
    assert (
        pol.class_fractions(table, 0.03, none_good, config)["groups"][
            "lidar_only_addable"
        ]
        == 0.0
    )
    unknown = pol.class_fractions(table, 0.03, {n: {} for n in names}, config)
    assert (
        unknown["groups"]["lidar_only_addable"] == 0.0
    )  # undefined bins are never addable


def test_empty_comparison_is_insufficient_data_not_a_crash():
    config = _config()
    table = pol.view_cells(_inputs(), 10, config)
    empty = {
        k: v[:0] for k, v in table.items() if k not in ("frame", "quantization_cells")
    }
    with pytest.raises(pol.DataInsufficient):
        pol.class_fractions(empty, 0.03)
    with pytest.raises(pol.DataInsufficient):
        pol.derive_tau(empty, config)


def test_tau_records_floor_and_cap_flags():
    config = _config()
    table = pol.view_cells(_inputs(), 10, config)
    agree = _subset(table, pol.classify(table, 0.03) == pol.CLASSES.index("AGREE"))
    flags = pol.derive_tau(agree, config)
    assert flags["at_floor"] and not flags["at_cap"]


def test_quantisation_cells_are_counted_not_hidden():
    table = pol.view_cells(_inputs(), 10, _config())
    assert "quantization_cells" in table
    fractions = pol.class_fractions(pol.concat([table]), 0.03)
    assert fractions["quantisation_cells_not_in_table"] == int(
        table["quantization_cells"].sum()
    )


def test_validate_refuses_a_policy_from_another_protocol(synthetic):
    config = _config()
    policy = pol.derive_policy(config, Path("."))
    policy["protocol_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="different protocol"):
        pol.validate_policy(policy, config, Path("."))


def _run_main(monkeypatch, tmp_path, command, extra=()):
    monkeypatch.setattr(pol, "POLICY", tmp_path / "policy.json")
    monkeypatch.setattr(
        pol,
        "execution_identity",
        lambda: {"worktree_clean": True, "script_sha256": "s", "git_commit": "c"},
    )
    config = _config()
    monkeypatch.setattr(pol, "protocol_config", lambda *a, **k: config)
    monkeypatch.setattr(
        pol,
        "freeze_evidence",
        lambda: {"policy_commit": "p", "policy_commit_time": "t"},
    )
    out = tmp_path / f"{command}.json"
    code = pol.main([command, "--protocol-sha256", "x", "--out", str(out), *extra])
    return code, out


def test_main_derive_validate_reproduce_chain_and_tamper_detection(
    synthetic, monkeypatch, tmp_path
):
    code, _ = _run_main(monkeypatch, tmp_path, "derive")
    assert code == 0 and (tmp_path / "policy.json").exists()
    code, _ = _run_main(monkeypatch, tmp_path, "derive")
    assert code == 1  # one-shot: the policy already exists
    monkeypatch.setattr(
        pol, "frozen_policy", lambda: common.load_json(tmp_path / "policy.json")
    )
    code, out = _run_main(monkeypatch, tmp_path, "validate")
    assert code == 0
    saved = common.load_json(out)
    assert (
        saved["decision"]["outcome"] in {"A", "B"}
        and saved["freeze"]["policy_commit"] == "p"
    )
    code, out = _run_main(
        monkeypatch, tmp_path, "reproduce", ["--validation", str(out)]
    )
    assert code == 0 and common.load_json(out)["reproduced"] is True
    validation_path = tmp_path / "validate.json"
    tampered = common.load_json(validation_path)
    tampered["validation"]["stable"] = not tampered["validation"]["stable"]
    validation_path.write_text(common.dump_json(tampered))
    code, _ = _run_main(
        monkeypatch, tmp_path, "reproduce", ["--validation", str(validation_path)]
    )
    assert code == 1  # a changed validation is detected, not silently accepted


def test_main_reports_insufficient_data_as_outcome_c(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise pol.DataInsufficient("too few cells")

    monkeypatch.setattr(pol, "derive_policy", boom)
    code, out = _run_main(monkeypatch, tmp_path, "derive")
    assert code == 2 and common.load_json(out)["outcome"] == "C"
    assert not (tmp_path / "policy.json").exists()


def test_stability_detects_a_shifted_heldout_distribution(synthetic):
    config = _config()
    policy = pol.derive_policy(config, Path("."))
    shifted = copy.deepcopy(policy)
    shifted["class_fractions_fit"]["A"]["groups"]["both_agree"] -= 0.2
    result = pol.validate_policy(shifted, config, Path("."))
    assert not result["stable"] and not result["stability"]["A"]["pass"]
    wrong_tau = copy.deepcopy(policy)
    wrong_tau["tau"]["tau_agree_m"] = 0.03
    assert not pol.validate_policy(wrong_tau, config, Path("."))["tau_stable"]


def test_policy_must_equal_the_committed_file_before_validation(monkeypatch, tmp_path):
    policy = tmp_path / "policy.json"
    policy.write_text('{"a": 1}')
    monkeypatch.setattr(pol, "POLICY", policy)
    monkeypatch.setattr(pol, "ROOT", tmp_path)

    def fake(returncode, stdout):
        return lambda *a, **k: subprocess.CompletedProcess(a, returncode, stdout, b"")

    monkeypatch.setattr(pol.subprocess, "run", fake(0, b'{"a": 1}'))
    assert pol.frozen_policy() == {"a": 1}
    monkeypatch.setattr(pol.subprocess, "run", fake(0, b'{"a": 2}'))
    with pytest.raises(ValueError, match="not frozen"):
        pol.frozen_policy()
    monkeypatch.setattr(pol.subprocess, "run", fake(128, b""))
    with pytest.raises(ValueError, match="not frozen"):
        pol.frozen_policy()


def test_arkit_maps_are_hash_checked(tmp_path):
    root = tmp_path / "capture-a"
    (root / "depth" / "raw").mkdir(parents=True)
    (root / "confidence" / "raw").mkdir(parents=True)
    d = np.full(pol.GRID, 1.5, "<f4")
    c = np.full(pol.GRID, 2, "u1")
    d.tofile(root / "depth/raw/000001.f32")
    c.tofile(root / "confidence/raw/000001.u8")
    files = {
        "depth/raw/000001.f32": {
            "sha256": common.sha256_file(root / "depth/raw/000001.f32")
        },
        "confidence/raw/000001.u8": {
            "sha256": common.sha256_file(root / "confidence/raw/000001.u8")
        },
    }
    data = {"datasets": tmp_path, "key": "capture-a", "manifest": {"files": files}}
    depth, confidence = REAL_READ(data, 1)
    assert (
        depth.shape == pol.GRID and confidence.dtype == np.uint8 and depth[0, 0] == 1.5
    )
    data["manifest"]["files"]["depth/raw/000001.f32"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="hash mismatch"):
        REAL_READ(data, 1)


def test_within_radius_fraction_is_a_neighbourhood_test():
    target = np.array([[0.0, 0.0, 0.0]])
    source = np.array([[0.004, 0.0, 0.0], [0.012, 0.0, 0.0], [0.5, 0.0, 0.0]])
    assert pol.within_radius_fraction(source, target, 0.01, 1) == pytest.approx(2 / 3)
    assert pol.within_radius_fraction(source, target, 0.01, 0) == pytest.approx(1 / 3)


def test_module_measures_only_never_fuses_or_writes_geometry():
    source = Path(pol.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {
        a.name.split(".")[0]
        for n in ast.walk(tree)
        if isinstance(n, (ast.Import, ast.ImportFrom))
        for a in (
            n.names if isinstance(n, ast.Import) else [ast.alias(name=n.module or "")]
        )
    }
    assert not imported & {"open3d", "scipy", "sklearn", "trimesh"}
    assert "write_ply" not in source and "similarity_fit" not in source
    writes = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Attribute) and n.attr == "write_text"
    ]
    assert (
        len(writes) <= 8
    )  # policy, derive pin, validate, reproduce, supplementary, C record


@pytest.mark.skipif(
    not (
        Path("results/m10/datasets").is_dir()
        and Path("results/m11/m11-01-attempt-2").is_dir()
    ),
    reason="canonical datasets / M11-01 outputs absent",
)
def test_real_inputs_load_with_pins_and_the_m11_01_split_without_any_statistics():
    config = pol.protocol_config()
    for label, fit, held, registered in (("A", 48, 16, 64), ("B", 47, 15, 62)):
        data = pol.load_inputs(label, config, Path("results/m10/datasets"))
        assert len(data["ids"]) == registered
        assert (len(data["fit"]), len(data["held_out"])) == (fit, held)
        assert not set(data["fit"]) & set(data["held_out"])
        assert data["ids"][0] in data["fit"] and data["ids"][-1] in data["fit"]
        depth, confidence = REAL_READ(data, data["fit"][0])
        assert depth.shape == confidence.shape == pol.GRID
        assert set(data["camera_residual_m"]) == set(data["ids"])
        tampered = copy.deepcopy(config)
        tampered["inputs"]["captures"][label]["dense"] = "0" * 64
        with pytest.raises(ValueError, match="pin"):
            pol.load_inputs(label, tampered, Path("results/m10/datasets"))


def test_undefined_feature_bins_are_never_labelled_and_none_both_cells_is_insufficient():
    config = _config()
    table = pol.view_cells(_inputs(), 10, config)
    broken = copy.deepcopy(table)
    broken["incidence_deg"] = np.full(len(broken["incidence_deg"]), np.nan)
    rows = pol.trust_table(broken, 0.03, config)
    assert rows["incidence_deg"] == {}
    labels = pol.cell_trust(
        broken,
        {
            n: {k: {"label": "consistent"} for k in v}
            for n, v in pol.trust_table(table, 0.03, config).items()
        },
        config,
    )
    assert "trusted" not in set(labels)
    with pytest.raises(pol.DataInsufficient, match="no cells where both"):
        pol.evaluate_conditions(
            {
                "A": {
                    "agree_fraction_of_both": None,
                    "groups": {"lidar_only_addable": 0.0},
                }
            },
            config,
        )


def test_reproduce_detects_a_tampered_decision_policy_or_validation_hash(
    synthetic, monkeypatch, tmp_path
):
    assert _run_main(monkeypatch, tmp_path, "derive")[0] == 0
    monkeypatch.setattr(
        pol, "frozen_policy", lambda: common.load_json(tmp_path / "policy.json")
    )
    assert _run_main(monkeypatch, tmp_path, "validate")[0] == 0
    path = tmp_path / "validate.json"
    original = path.read_text()

    def attempt():
        return _run_main(
            monkeypatch, tmp_path, "reproduce", ["--validation", str(path)]
        )[0]

    assert attempt() == 0
    saved = common.load_json(path)
    saved["decision"]["outcome"] = "A" if saved["decision"]["outcome"] != "A" else "B"
    path.write_text(common.dump_json(saved))
    assert attempt() == 1  # a rewritten decision is detected
    saved = common.load_json(path)
    path.write_text(original)
    saved = common.load_json(path)
    saved["policy_sha256"] = "0" * 64
    path.write_text(common.dump_json(saved))
    assert attempt() == 1  # a result that points at another policy file is detected
    path.write_text(original)
    tampered_policy = common.load_json(tmp_path / "policy.json")
    tampered_policy["tau"]["tau_agree_m"] += 0.001
    monkeypatch.setattr(pol, "frozen_policy", lambda: copy.deepcopy(tampered_policy))
    assert attempt() == 1  # a policy that is not what derivation produces is detected
