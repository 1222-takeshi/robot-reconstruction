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
