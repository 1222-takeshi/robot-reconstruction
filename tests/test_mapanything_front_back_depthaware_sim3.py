import hashlib
import json

import numpy as np
import pytest
from PIL import Image

from scripts import mapanything_front_back_depthaware_sim3 as depthaware
from scripts import mapanything_front_back_registration as registration


def _correspondence(index, group, fold, *, offset=0.0):
    back = np.array([index, index % 3, index % 5], dtype=float) + offset
    rotation = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    front = 1.7 * rotation @ back + np.array([4.0, -2.0, 0.5])
    return {
        "match_id": f"match-{index}",
        "pair_group": group,
        "pair_group_fold": fold,
        "front_xyz": front.tolist(),
        "back_xyz": back.tolist(),
        "front": {
            "pixel_rgb_hsv_diagnostic": {"continuous_green_chroma_score_0_1": 0.2}
        },
        "back": {
            "pixel_rgb_hsv_diagnostic": {"continuous_green_chroma_score_0_1": 0.3}
        },
    }


def test_processed_image_pixel_sampling_respects_width_height_and_rgb_channels():
    image = Image.new("RGB", (294, 518), (20, 20, 20))
    image.putpixel((293, 517), (0, 255, 0))

    result = depthaware._rgb_hsv_and_green_score(image, 293.0, 517.0)

    assert result["pixel_xy_integer"] == [293, 517]
    assert result["center_rgb"] == [0, 255, 0]
    assert result["patch_mean_rgb_hsv_h_degrees_s_v_0_1"][0] == pytest.approx(120.0)
    assert result["continuous_green_chroma_score_0_1"] > 0.0
    with pytest.raises(ValueError, match="outside"):
        depthaware._rgb_hsv_and_green_score(image, 294.0, 517.0)


def test_duplicate_handling_keeps_one_deterministic_pair_and_preserves_provenance():
    first = {
        "pair_group": "z-front|z-back",
        "match_id": "z-match",
        "front_xyz": [1.000000001, 2.0, 3.0],
        "back_xyz": [4.0, 5.0, 6.0],
    }
    second = {
        "pair_group": "a-front|a-back",
        "match_id": "a-match",
        "front_xyz": [1.000000002, 2.0, 3.0],
        "back_xyz": [4.0, 5.0, 6.0],
    }
    unique, report = depthaware.select_exact_duplicate_representatives([first, second])

    assert len(unique) == 1
    assert unique[0]["match_id"] == "a-match"
    assert unique[0]["duplicate_source_match_ids"] == ["a-match", "z-match"]
    assert report["exact_duplicate_3d_pair_observations_removed"] == 1
    assert report["unique_3d_pair_count"] == 1


def test_cross_fold_location_overlap_reports_shared_single_side_landmarks():
    first = _correspondence(0, "front-a|back-a", 0)
    second = _correspondence(1, "front-b|back-b", 1)
    third = _correspondence(2, "front-c|back-c", 1)
    second["front_xyz"] = first["front_xyz"]
    third["front_xyz"] = first["front_xyz"]
    second["back_xyz"] = [100.0, 100.0, 100.0]

    overlap = depthaware.cross_fold_location_overlap([third, first, second])

    assert overlap["folding_unit"] == "image-pair group"
    assert (
        overlap["single_side_locations"]["front"][
            "location_keys_spanning_multiple_folds"
        ]
        == 1
    )
    assert (
        overlap["single_side_locations"]["front"][
            "observations_at_locations_spanning_multiple_folds"
        ]
        == 3
    )
    assert (
        overlap["single_side_locations"]["back"][
            "location_keys_spanning_multiple_folds"
        ]
        == 0
    )
    assert overlap["exact_3d_pair_locations_spanning_folds"] == 0
    assert "not fully independent" in overlap["interpretation"]


def test_group_fold_matches_the_precommitted_sha256_prefix_rule():
    key = "front.jpg|back.jpg"
    expected = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16) % 4

    assert registration.pair_group_fold(key, folds=4) == expected
    assert registration.pair_group_fold(key, folds=4) == expected


def test_manifest_validation_keeps_unstable_secondary_out_of_estimator():
    rows = []
    for index in range(96):
        stable = index < 92
        rows.append(
            {
                "match_id": f"match-{index}",
                "pair_group": f"f{index}.jpg|b{index}.jpg",
                "bilateral_mapping": True,
                "primary_stable_bilateral": stable,
                "estimator_selected": stable,
                "front_xyz": [float(index), 1.0, 2.0],
                "back_xyz": [float(index), 3.0, 4.0],
            }
        )
    manifest = {
        "correspondences": rows,
        "mapping": {"bilateral_total": 96},
        "deduplication": {"estimator_rows_count": 92},
    }

    assert len(depthaware.estimator_rows_from_manifest(manifest)) == 92
    rows[-1]["estimator_selected"] = True
    manifest["deduplication"]["estimator_rows_count"] = 93
    with pytest.raises(ValueError, match="unstable/secondary"):
        depthaware.estimator_rows_from_manifest(manifest)


def test_frozen_manifest_and_prefit_audit_hashes_are_fail_closed(tmp_path, monkeypatch):
    manifest_path = tmp_path / "manifest.json"
    audit_path = tmp_path / "audit.json"
    audit_path.write_text("{}\n", encoding="utf-8")
    rows = []
    for index in range(96):
        stable = index < 92
        rows.append(
            {
                "match_id": f"match-{index}",
                "pair_group": f"f{index}.jpg|b{index}.jpg",
                "bilateral_mapping": True,
                "primary_stable_bilateral": stable,
                "estimator_selected": stable,
                "front_xyz": [float(index), 1.0, 2.0],
                "back_xyz": [float(index), 3.0, 4.0],
            }
        )
    manifest = {
        "correspondences": rows,
        "mapping": {"bilateral_total": 96},
        "deduplication": {"estimator_rows_count": 92},
        "pre_fit_image_only_background_audit": {
            "artifact": str(audit_path),
            "sha256": depthaware.sha256_file(audit_path),
        },
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    manifest_hash = depthaware.sha256_file(manifest_path)
    monkeypatch.setattr(depthaware, "REPO", tmp_path)

    loaded, actual_hash = depthaware._load_expected_manifest(
        manifest_path, manifest_hash, depthaware.sha256_file(audit_path)
    )
    assert actual_hash == manifest_hash
    assert len(depthaware.estimator_rows_from_manifest(loaded)) == 92
    with pytest.raises(ValueError, match="manifest SHA-256"):
        depthaware._load_expected_manifest(
            manifest_path, "0" * 64, depthaware.sha256_file(audit_path)
        )


def test_four_group_folds_hold_out_whole_groups_and_recover_one_sim3(monkeypatch):
    rows = []
    for fold in range(4):
        # Find a deterministic image-pair key assigned to this fold.
        group_id = 0
        while True:
            group = f"front-{fold}-{group_id}.jpg|back-{fold}-{group_id}.jpg"
            if registration.pair_group_fold(group, folds=4) == fold:
                break
            group_id += 1
        for point in range(4):
            index = fold * 4 + point
            rows.append(_correspondence(index, group, fold))
    monkeypatch.setattr(depthaware, "RANSAC_ITERATIONS", 100)

    report = depthaware.evaluate_folds(
        rows,
        front_extent=30.0,
        back_extent=20.0,
        normalization_extent=12.0,
    )

    assert report["estimated_fold_count"] == 4
    assert report["folds"]["0"]["ransac_seed"] == 108
    for fold in range(4):
        result = report["folds"][str(fold)]
        assert result["status"] == "estimated"
        assert result["held_out_group_count"] == 1
        assert result["fit_group_count"] == 3
        assert result["fit_consensus_count"] == 12
        assert result["held_out_residuals_normalized"]["p95"] < 1e-8
        assert result["transform"]["scale"] == pytest.approx(1.7)
        assert result["transform"]["det_rotation"] == pytest.approx(1.0)

    repeat = depthaware.evaluate_folds(
        rows,
        front_extent=30.0,
        back_extent=20.0,
        normalization_extent=12.0,
    )
    assert repeat["folds"] == report["folds"]
    assert report["transform_stability"]["max_rotation_degrees"] == pytest.approx(
        0.0, abs=2e-6
    )
    assert report["transform_stability"][
        "max_abs_scale_ratio_minus_one"
    ] == pytest.approx(0.0, abs=1e-12)
    assert report["transform_stability"][
        "max_translation_displacement_normalized"
    ] == pytest.approx(0.0, abs=1e-12)


def test_image_only_background_diagnostic_has_no_registration_result_input():
    image = Image.new("RGB", (10, 10), (0, 255, 0))
    low = depthaware._rgb_hsv_and_green_score(image, 5.0, 5.0)
    image.paste((180, 40, 30), (0, 0, 10, 10))
    high_or_low = depthaware._rgb_hsv_and_green_score(image, 5.0, 5.0)

    assert (
        low["continuous_green_chroma_score_0_1"]
        > high_or_low["continuous_green_chroma_score_0_1"]
    )
    assert "residual" not in low
    assert "inlier" not in low


def test_failed_registration_cannot_emit_accepted_transform_manifest(tmp_path):
    destination = tmp_path / "accepted-registration.json"

    assert not depthaware.write_accepted_registration_manifest(
        destination, {"outcome": "C"}, accepted=False
    )
    assert not destination.exists()
    with pytest.raises(ValueError, match="passing registration evidence gate"):
        depthaware.write_accepted_registration_manifest(
            destination,
            {"outcome": "C", "registration_acceptance": {"accepted": False}},
            accepted=True,
        )
    assert not destination.exists()


def test_completed_outcome_c_is_machine_readable_and_never_accepted():
    report = depthaware.apply_outcome_decision(
        {"sim3_estimation": {"estimated_fold_count": 4}},
        "C",
        "depth-aware mapping improved stability but evidence gates failed",
    )

    assert report["outcome"] == "C"
    assert report["registration_acceptance"]["accepted"] is False
    assert (
        "evidence gates failed" in report["registration_acceptance"]["decision_basis"]
    )


def test_point_pair_transform_rejects_reflection_and_nonpositive_scale():
    points = np.asarray([[0.0, 0.0, 0.0]])
    with pytest.raises(ValueError, match="positive"):
        registration.sim3_apply(
            points,
            {"scale": 0.0, "rotation": np.eye(3), "translation": np.zeros(3)},
        )
    with pytest.raises(ValueError, match="proper"):
        registration.sim3_apply(
            points,
            {
                "scale": 1.0,
                "rotation": np.diag([-1.0, 1.0, 1.0]),
                "translation": np.zeros(3),
            },
        )
