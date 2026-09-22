"""Tests for chronological model ordering in the frontier diagnostic."""

import hashlib

from scripts.run_colmap_main_front_frontier_ablation import (
    _validate_unique_supplementary_content,
)
from scripts.run_colmap_main_front_frontier_chain import (
    _chronological_models,
    _support_window,
)


def test_chronological_models_orders_supplementary_members_independently() -> None:
    timestamps = {
        "frame_000003_t000019_700000.jpg": 19.7,
        "frame_000036_t000019_500000.jpg": 19.5,
        "frame_000041_t000022_000000.jpg": 22.0,
        "frame_000045_t000023_900000.jpg": 23.9,
    }
    early = {
        "frame_000036_t000019_500000.jpg": object(),
        "frame_000003_t000019_700000.jpg": object(),
    }
    later = {
        "frame_000041_t000022_000000.jpg": object(),
        "frame_000045_t000023_900000.jpg": object(),
    }

    ordered, memberships = _chronological_models([later, early], timestamps)

    assert ordered == [early, later]
    assert memberships == [set(early), set(later)]


def test_chronological_models_canonical_only_is_order_independent() -> None:
    timestamps = {
        "frame_000036_t000019_500000.jpg": 19.5,
        "frame_000041_t000022_000000.jpg": 22.0,
    }
    early = {"frame_000036_t000019_500000.jpg": object()}
    later = {"frame_000041_t000022_000000.jpg": object()}

    normal, normal_memberships = _chronological_models([early, later], timestamps)
    reversed_models, reversed_memberships = _chronological_models(
        [later, early], timestamps
    )

    assert normal == reversed_models == [early, later]
    assert normal_memberships == reversed_memberships == [set(early), set(later)]


def test_chronological_models_allows_a_frontier_overlap() -> None:
    timestamps = {"early": 19.0, "shared": 21.0, "later": 22.0}
    early = {"early": object(), "shared": object()}
    later = {"shared": object(), "later": object()}

    ordered, memberships = _chronological_models([later, early], timestamps)

    assert ordered == [early, later]
    assert memberships == [set(early), set(later)]


def test_support_window_excludes_registered_supplementary_anchors() -> None:
    candidates = [
        {"name": "early-anchor", "timestamp_seconds": 19.7},
        {"name": "target", "timestamp_seconds": 19.9},
        {"name": "later-anchor", "timestamp_seconds": 23.9},
    ]

    assert _support_window(candidates, 19.7, 22.0) == {"target"}


def test_supplementary_content_must_not_duplicate_canonical(tmp_path) -> None:
    candidate = tmp_path / "candidate.jpg"
    candidate.write_bytes(b"same")
    records = [
        {"filename": "canonical.jpg", "sha256": hashlib.sha256(b"same").hexdigest()}
    ]

    try:
        _validate_unique_supplementary_content(
            records, [{"filename": candidate.name}], tmp_path
        )
    except ValueError as error:
        assert "duplicates" in str(error)
    else:
        raise AssertionError("duplicate content must be rejected")


def test_supplementary_content_must_match_manifest_hash(tmp_path) -> None:
    candidate = tmp_path / "candidate.jpg"
    candidate.write_bytes(b"candidate")

    try:
        _validate_unique_supplementary_content(
            [
                {
                    "filename": "canonical.jpg",
                    "sha256": hashlib.sha256(b"canonical").hexdigest(),
                }
            ],
            [{"filename": candidate.name, "sha256": "not-the-content-hash"}],
            tmp_path,
        )
    except ValueError as error:
        assert "hash" in str(error)
    else:
        raise AssertionError("manifest hash mismatch must be rejected")
