from __future__ import annotations

import json
import struct

import numpy as np
import pytest
from m10_fixtures import make_world

from scripts import m10_common as common
from scripts import m10_evaluate as ev
from scripts import m10_intake


def write_ply(path, vertices, faces=None):
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        f"element vertex {len(vertices)}\n"
        "property float x\nproperty float y\nproperty float z\n"
    )
    if faces is not None:
        header += f"element face {len(faces)}\nproperty list uchar int vertex_indices\n"
    body = np.asarray(vertices, dtype="<f4").tobytes()
    for face in faces if faces is not None else []:
        body += struct.pack("<B3i", 3, *face)
    path.write_bytes((header + "end_header\n").encode() + body)


def box_points(low, high, step=0.004):
    axes = [np.arange(lo, hi + 1e-9, step) for lo, hi in zip(low, high, strict=True)]
    grid = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    shell = np.any((np.abs(grid - low) < 1e-9) | (np.abs(grid - high) < 1e-9), axis=1)
    return grid[shell]


@pytest.fixture
def world(tmp_path, monkeypatch):
    world = make_world(tmp_path, monkeypatch)
    world["frozen_record"] = m10_intake.run(
        world["capture_dir"], world["out_root"], world["frozen"], True
    )
    return world


def candidate(world, tmp_path, *, key="capture-a", scale=1.0, frame="CANDIDATE_LOCAL"):
    """Robot box points and ARKit poses expressed in a scaled local frame."""
    capture = world["frozen_record"]["captures"][key]
    tier = capture["view_selection"]["tiers"]["medium"]["frame_indices"]
    run = tmp_path / f"run-{key}-{scale}-{frame}"
    run.mkdir()
    rotation = np.array([[0.0, 0, 1], [0, 1, 0], [-1, 0, 0]])
    local = np.eye(4)
    local[:3, :3] = scale * rotation
    if frame == "ARKIT_WORLD":
        local = np.eye(4)
    points = box_points((-0.05, 0.0, -0.05), (0.05, 0.08, 0.05))
    write_ply(run / "dense.ply", points @ local[:3, :3].T)
    poses = world["out_root"] / key / "poses/poses.jsonl"
    lines = []
    for line in poses.read_text().splitlines():
        record = json.loads(line)
        if record["frame_index"] in tier:
            c2w = np.asarray(record["camera_transform"])
            moved = local @ c2w
            moved[:3, :3] /= scale  # keep rotation orthonormal
            lines.append(
                json.dumps(
                    {
                        "frame_index": record["frame_index"],
                        "camera_to_world": moved.tolist(),
                    }
                )
            )
    (run / "poses.jsonl").write_text("\n".join(lines) + "\n")
    manifest = {
        "contract_version": "m10-candidate-v1",
        "candidate_id": f"{capture['label']}-candidate/synthetic/medium/run1",
        "method": {
            "name": "synthetic",
            "version": "0",
            "commit": {"unavailable": "test"},
        },
        "model": {"unavailable": "no learned model"},
        "capture": {
            "key": key,
            "label": capture["label"],
            "session_uuid": capture["session_uuid"],
            "package_digest_sha256": capture["package_digest_sha256"],
        },
        "input": {"tier": "medium", "frame_indices": tier},
        "command": "synthetic",
        "seed": 0,
        "environment": {"python": "test"},
        "status": "COMPLETED",
        "scale_class": "METRIC_NATIVE" if scale == 1.0 else "ARBITRARY_SCALE",
        "coordinate_frame": frame,
        "runtime": {
            "wall_clock_s": 1.5,
            "gpu_time_s": {"unavailable": "cpu only"},
            "peak_vram_mb": {"unavailable": "cpu only"},
            "peak_cpu_ram_mb": 100,
        },
        "artifacts": {
            "camera_poses": {
                "path": "poses.jsonl",
                "sha256": common.sha256_file(run / "poses.jsonl"),
            },
            "sparse_points": {"unavailable": "method has no sparse stage"},
            "dense_points": {
                "path": "dense.ply",
                "sha256": common.sha256_file(run / "dense.ply"),
            },
            "mesh": {"unavailable": "point method"},
            "logs": {"unavailable": "test"},
        },
        "registered_frame_indices": tier,
        "notes": "",
    }
    path = run / "candidate.json"
    path.write_text(json.dumps(manifest))
    return path, manifest


def test_contract_accepts_unavailable_and_rejects_null_or_missing(world, tmp_path):
    _, manifest = candidate(world, tmp_path)
    frozen = world["frozen_record"]
    ev.validate_candidate(manifest, frozen)
    bad = json.loads(json.dumps(manifest))
    bad["runtime"]["peak_vram_mb"] = None
    with pytest.raises(common.ContractError, match="null"):
        ev.validate_candidate(bad, frozen)
    bad = json.loads(json.dumps(manifest))
    bad["runtime"]["peak_vram_mb"] = {"unavailable": ""}
    with pytest.raises(common.ContractError):
        ev.validate_candidate(bad, frozen)
    del bad["seed"]
    with pytest.raises(common.ContractError, match="missing"):
        ev.validate_candidate(bad, frozen)


def test_contract_rejects_combined_or_mislabelled_captures(world, tmp_path):
    _, manifest = candidate(world, tmp_path)
    frozen = world["frozen_record"]
    b = frozen["captures"]["capture-b"]
    mixed = json.loads(json.dumps(manifest))
    mixed["capture"]["session_uuid"] = b["session_uuid"]
    with pytest.raises(common.ContractError, match="session_uuid"):
        ev.validate_candidate(mixed, frozen)
    mixed = json.loads(json.dumps(manifest))
    mixed["input"]["frame_indices"] = b["view_selection"]["tiers"]["medium"][
        "frame_indices"
    ]
    with pytest.raises(common.ContractError, match="frozen tier"):
        ev.validate_candidate(mixed, frozen)
    mixed = json.loads(json.dumps(manifest))
    mixed["candidate_id"] = "B-candidate/synthetic/medium/run1"
    with pytest.raises(common.ContractError, match="A-candidate"):
        ev.validate_candidate(mixed, frozen)
    mixed = json.loads(json.dumps(manifest))
    mixed["capture"] = [manifest["capture"], manifest["capture"]]
    with pytest.raises(common.ContractError, match="one object"):
        ev.validate_candidate(mixed, frozen)


def test_arbitrary_scale_cannot_claim_arkit_world(world, tmp_path):
    _, manifest = candidate(world, tmp_path, scale=2.0)
    manifest["coordinate_frame"] = "ARKIT_WORLD"
    with pytest.raises(common.ContractError, match="METRIC"):
        ev.validate_candidate(manifest, world["frozen_record"])


def test_artifact_hash_mismatch_is_rejected(world, tmp_path):
    path, _ = candidate(world, tmp_path)
    (path.parent / "dense.ply").write_bytes(b"tampered")
    with pytest.raises(common.ContractError, match="sha256"):
        ev.evaluate(path, world["out_root"], tmp_path / "out", render=False)


def test_similarity_fit_recovers_scale_without_changing_scale_class(world, tmp_path):
    path, _ = candidate(world, tmp_path, scale=2.0)
    result = ev.evaluate(path, world["out_root"], tmp_path / "out", render=False)
    frame = result["evaluation_frame"]
    assert frame["method"] == "umeyama similarity"
    assert frame["fitted_scale"] == pytest.approx(0.5, rel=1e-6)
    assert frame["pose_alignment_rms_m"] < 1e-6
    assert result["scale_class"] == "ARBITRARY_SCALE"
    band = result["metrics"]["robot_band"]
    assert band["robust_extent_m_p1_p99"] == pytest.approx([0.1, 0.07, 0.1], abs=0.01)


def test_metric_candidate_is_never_rescaled(world, tmp_path):
    path, _ = candidate(world, tmp_path, frame="ARKIT_WORLD")
    result = ev.evaluate(path, world["out_root"], tmp_path / "out", render=False)
    assert result["evaluation_frame"]["method"] == "identity (ARKIT_WORLD)"
    assert result["evaluation_frame"]["pose_alignment_rms_m"] == 0.0


def test_end_to_end_is_deterministic_and_renders(world, tmp_path):
    path, _ = candidate(world, tmp_path, scale=2.0)
    first = ev.evaluate(path, world["out_root"], tmp_path / "o1", render=True)
    second = ev.evaluate(path, world["out_root"], tmp_path / "o2", render=True)
    assert common.dump_json(first) == common.dump_json(second)
    assert {"overview.png", "top.png", "front_pos_z.png", "side_pos_x.png"} <= set(
        first["renders"]
    )
    assert sum(name.startswith("slice_") for name in first["renders"]) == 4
    metrics = first["metrics"]
    assert metrics["mesh"] == {"unavailable": "no mesh artifact"}
    assert metrics["geometry_source"] == "dense_points"
    assert len(first["renders"]) == 10
    assert "sparse_points_count" not in metrics
    assert first["runtime"]["peak_vram_mb"] == {"unavailable": "cpu only"}
    assert metrics["robot_band"]["component_count"] == 1


def test_failed_run_reports_unavailable_metrics(world, tmp_path):
    path, manifest = candidate(world, tmp_path)
    manifest["status"] = "OOM"
    path.write_text(json.dumps(manifest))
    result = ev.evaluate(path, world["out_root"], tmp_path / "out", render=False)
    assert ev.is_unavailable(result["metrics"])
    gates = ev.gate_status(result, common.load_config()["gates"], None)
    assert gates == {"gate1": "FAIL: status OOM"}


def test_completed_candidate_must_supply_registered_poses(world, tmp_path):
    path, manifest = candidate(world, tmp_path)
    frozen = world["frozen_record"]
    bad = json.loads(json.dumps(manifest))
    bad["artifacts"]["camera_poses"] = {"unavailable": "skip the pose check"}
    with pytest.raises(common.ContractError, match="camera_poses"):
        ev.validate_candidate(bad, frozen)
    manifest["registered_frame_indices"] = manifest["registered_frame_indices"][:-1]
    path.write_text(json.dumps(manifest))
    with pytest.raises(common.ContractError, match="exactly the registered"):
        ev.evaluate(path, world["out_root"], tmp_path / "out", render=False)


def test_artifact_paths_must_stay_in_run_dir(world, tmp_path):
    _, manifest = candidate(world, tmp_path)
    manifest["artifacts"]["logs"] = {"path": "../x.log", "sha256": "0" * 64}
    with pytest.raises(common.ContractError, match="run dir"):
        ev.validate_candidate(manifest, world["frozen_record"])


def test_collinear_cameras_cannot_be_placed():
    line = np.array([[0.0, 0, 0], [1, 0, 0], [2, 0, 0], [3, 0, 0], [4, 0, 0]])
    with pytest.raises(common.ContractError, match="collinear"):
        common.similarity_fit(line, line, with_scale=True)


def test_mislabelled_metric_scale_fails_gate2(world, tmp_path):
    path, manifest = candidate(world, tmp_path, scale=2.0)
    manifest["scale_class"] = "METRIC_PRIOR_ASSISTED"  # wrong claim, rigid fit
    path.write_text(json.dumps(manifest))
    result = ev.evaluate(path, world["out_root"], tmp_path / "out", render=False)
    assert result["evaluation_frame"]["scale_free_fitted_scale"] == pytest.approx(0.5)
    gates = ev.gate_status(result, common.load_config()["gates"], None)
    assert gates["gate2"].startswith("FAIL") and "metric scale" in gates["gate2"]


def test_mesh_is_surface_sampled_and_scored_in_evaluation_units(world, tmp_path):
    path, manifest = candidate(world, tmp_path, scale=0.01)
    run = path.parent
    vertices = (
        np.array(
            [
                [-0.04, 0.02, -0.04],
                [0.04, 0.02, -0.04],
                [0.0, 0.06, 0.04],
                [0.0, 0.02, 0.04],
            ]
        )
        * 0.01
    )
    local = np.array([[0.0, 0, 1], [0, 1, 0], [-1, 0, 0]])
    write_ply(run / "mesh.ply", vertices @ local.T, [[0, 1, 2], [0, 2, 3], [0, 1, 3]])
    manifest["artifacts"]["dense_points"] = {"unavailable": "mesh only"}
    manifest["artifacts"]["mesh"] = {
        "path": "mesh.ply",
        "sha256": common.sha256_file(run / "mesh.ply"),
    }
    path.write_text(json.dumps(manifest))
    result = ev.evaluate(path, world["out_root"], tmp_path / "out", render=False)
    metrics = result["metrics"]
    assert metrics["geometry_source"] == "mesh"
    # 1e-6 m^2 triangles would be degenerate in candidate units, not in meters
    assert metrics["mesh"]["degenerate_face_fraction"] == 0.0
    assert metrics["finite_points"] > 100  # surface samples, not 4 vertices


def test_components_and_noise_detect_split_geometry():
    config = common.load_config()["metrics"]
    one = box_points((0, 0, 0), (0.04, 0.04, 0.04))
    two = np.concatenate([one, one + [0.2, 0, 0]])
    stats = ev.component_stats(two, 0.01, 0.01)
    assert stats["component_count"] == 2
    assert stats["largest_component_fraction"] == pytest.approx(0.5)
    voxels = ev.voxel_centroids(np.concatenate([one, [[1.0, 1.0, 1.0]]]), 0.005)
    assert 0 < ev.isolated_fraction(voxels, 0.005, 2) < 0.01
    thick = ev.thickness_stats(one, config)
    assert thick["noise_voxels"] > 0


def test_mesh_stats_flag_degenerate_and_nonmanifold():
    config = common.load_config()["metrics"]
    vertices = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 1.0]])
    faces = np.array([[0, 1, 2], [0, 1, 3], [0, 1, 4], [2, 2, 3]])
    stats = ev.mesh_stats(vertices, faces, config)
    assert stats["degenerate_face_fraction"] == 0.25
    assert stats["nonmanifold_edge_fraction"] > 0


def test_ascii_and_binary_ply_agree(tmp_path):
    vertices = np.array([[0.0, 1.0, 2.0], [3.0, 4.0, 5.0], [6.0, 7.0, 8.0]])
    write_ply(tmp_path / "b.ply", vertices, [[0, 1, 2]])
    (tmp_path / "a.ply").write_text(
        "ply\nformat ascii 1.0\nelement vertex 3\nproperty float x\nproperty float y\n"
        "property float z\nelement face 1\nproperty list uchar int vertex_indices\n"
        "end_header\n0 1 2\n3 4 5\n6 7 8\n3 0 1 2\n"
    )
    a, b = ev.read_ply(tmp_path / "a.ply"), ev.read_ply(tmp_path / "b.ply")
    np.testing.assert_allclose(a["vertices"], b["vertices"])
    assert a["faces"].tolist() == b["faces"].tolist() == [[0, 1, 2]]


def _results(world, tmp_path):
    paths = []
    for key in ("capture-b", "capture-a"):
        path, _ = candidate(world, tmp_path, key=key, scale=2.0)
        result = ev.evaluate(path, world["out_root"], tmp_path / key, render=False)
        out = tmp_path / f"{key}.json"
        out.write_text(common.dump_json(result))
        paths.append(out)
    return paths


def test_summary_is_deterministic_grouped_and_rejects_mislabels(world, tmp_path):
    paths = _results(world, tmp_path)
    gates = common.load_config()["gates"]
    text = ev.summarize(paths, gates)
    assert text == ev.summarize(paths[::-1], gates)
    assert text.index("## capture-a / medium") < text.index("## capture-b / medium")
    assert "gate3 NOT_EVALUATED" in text
    bad = json.loads(paths[0].read_text())
    bad["capture"] = "capture-a"
    paths[0].write_text(json.dumps(bad))
    with pytest.raises(common.ContractError, match="capture mismatch"):
        ev.summarize(paths, gates)


def test_summary_rejects_stale_contract_results(world, tmp_path):
    paths = _results(world, tmp_path)
    stale = json.loads(paths[1].read_text())
    stale["config_sha256"] = "0" * 64
    paths[1].write_text(json.dumps(stale))
    with pytest.raises(common.ContractError, match="stale"):
        ev.summarize(paths, common.load_config()["gates"])


def test_baseline_is_pinned_by_id_and_hash(world, tmp_path):
    paths = _results(world, tmp_path)
    gates = common.load_config()["gates"]
    result = json.loads(paths[1].read_text())
    pins = tmp_path / "baselines.json"
    entry = {"candidate_id": result["candidate_id"], "result_sha256": "0" * 64}
    pins.write_text(json.dumps({"capture-a": {"medium": entry}}))
    with pytest.raises(common.ContractError, match="pinned baseline"):
        ev.summarize(paths, gates, pins)
    entry["result_sha256"] = common.sha256_file(paths[1])
    pins.write_text(json.dumps({"capture-a": {"medium": entry}}))
    text = ev.summarize(paths, gates, pins)
    assert "gate3 BASELINE" in text


def test_evaluate_rejects_unfrozen_config_and_rewritten_poses(world, tmp_path):
    path, _ = candidate(world, tmp_path)
    poses = world["out_root"] / "capture-a" / "poses/poses.jsonl"
    poses.chmod(0o644)
    original = poses.read_text()
    poses.write_text(original.replace("0.", "1.", 1))
    with pytest.raises(common.ContractError, match="hash mismatch"):
        ev.evaluate(path, world["out_root"], tmp_path / "o1", render=False)
    poses.write_text(original)
    config = json.loads(common.CONFIG_PATH.read_text())
    config["roi"]["radius_m"] = 0.5
    common.CONFIG_PATH.write_text(json.dumps(config))
    with pytest.raises(common.ContractError, match="re-freeze"):
        ev.evaluate(path, world["out_root"], tmp_path / "o2", render=False)
