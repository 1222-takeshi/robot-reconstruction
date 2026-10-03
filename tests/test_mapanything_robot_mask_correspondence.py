import numpy as np
import pytest

from scripts import mapanything_robot_mask_correspondence as rmc

cv2 = pytest.importorskip("cv2")


def test_erosion_is_single_7x7_and_subset():
    mask = np.zeros((518, 294), dtype=np.uint8)
    mask[100:120, 50:80] = 255
    effective = rmc.erode_effective(mask, cv2)
    assert not (effective & ~mask).any()
    rows, cols = np.nonzero(effective)
    # one 7x7 erosion removes exactly 3 px from each side of a rectangle
    assert (rows.min(), rows.max(), cols.min(), cols.max()) == (103, 116, 53, 76)


def test_thin_structure_vanishes_under_erosion():
    mask = np.zeros((518, 294), dtype=np.uint8)
    mask[200:203, 10:200] = 255  # 3 px wide stroke
    assert not rmc.erode_effective(mask, cv2).any()


def test_masked_features_stay_inside_effective_mask(tmp_path):
    rng = np.random.default_rng(0)
    image = (rng.random((518, 294)) * 255).astype(np.uint8)
    path = tmp_path / "view.png"
    cv2.imwrite(str(path), image)
    effective = np.zeros((518, 294), dtype=np.uint8)
    effective[150:350, 60:230] = 255
    key = ("front", "view.png")
    features, shapes, stats = rmc.extract_masked_features(
        {key: path}, {key: effective}, cv2
    )
    keypoints, _ = features[key]
    assert stats["front/view.png"]["keypoint_count"] == len(keypoints) > 0
    for kp in keypoints:
        x, y = int(np.floor(kp.pt[0] + 0.5)), int(np.floor(kp.pt[1] + 0.5))
        assert effective[y, x] == 255
    assert shapes[key] == (294, 518)


def test_image_plane_coverage_grid():
    assert rmc.image_plane_coverage([]) == {"grid_occupancy_4x4": 0}
    cov = rmc.image_plane_coverage([[1, 1], [293, 517], [150, 260]])
    assert cov["grid_occupancy_4x4"] == 3


def _analysis(**overrides):
    base = {
        "verified_f_group_count": 2,
        "bilateral_mappings": 10,
        "deduplicated_stable_rows": 10,
        "deduplicated_pair_group_count": 4,
        "distinct_front_views": 3,
        "distinct_back_views": 3,
        "largest_group_fraction": 0.4,
        "front_spatial_support": {"occupied_8cube_cells": 5},
        "back_spatial_support": {"occupied_8cube_cells": 5},
    }
    base.update(overrides)
    return base


def test_outcome_c_when_no_verified_group_and_no_mapping():
    decision = rmc.decide_outcome(
        _analysis(verified_f_group_count=0, bilateral_mappings=0)
    )
    assert decision == {"outcome": "C", "audit_required": False}


def test_outcome_b_when_quantitative_a_fails():
    assert rmc.decide_outcome(_analysis(largest_group_fraction=0.6))["outcome"] == "B"
    assert rmc.decide_outcome(_analysis(deduplicated_stable_rows=7))["outcome"] == "B"


def test_outcome_a_requires_visual_audit():
    decision = rmc.decide_outcome(_analysis())
    assert decision == {"outcome": "A_OR_B_PENDING_AUDIT", "audit_required": True}


def test_summarize_empty_run():
    records = [
        {
            "status": "fewer_than_8_mutual_matches",
            "raw_knn_query_count": 3,
            "mutual_ratio_match_count": 1,
            "fundamental_model_inlier_count": 0,
        }
    ]
    analysis = rmc.summarize([], {"front": {}, "back": {}}, records)
    assert analysis["verified_f_group_count"] == 0
    assert analysis["bilateral_mappings"] == 0
    assert analysis["deduplicated_stable_rows"] == 0
    assert rmc.decide_outcome(analysis)["outcome"] == "C"


def test_acceptance_record_hash_mismatch_fails_closed(tmp_path, monkeypatch):
    (tmp_path / "mask-acceptance-v1.json").write_text('{"accepted": true}')
    monkeypatch.setattr(rmc, "MASK_ROOT", tmp_path)
    with pytest.raises(ValueError, match="acceptance record hash mismatch"):
        rmc.load_accepted_masks({})
