from __future__ import annotations

import hashlib

import pytest

from scripts.run_colmap_main_front_pre_mapper_handoff import (
    _artifact_manifest,
    _copy_artifacts,
    _copy_verified,
    _database_artifacts,
    _initial_pairs,
    _normalized_models,
    _verify_input_hashes,
)


def test_raw_capture_preserves_database_and_wal_without_opening_sqlite(
    tmp_path,
) -> None:
    source = tmp_path / "work"
    source.mkdir()
    database = source / "database.db"
    database.write_bytes(b"database")
    (source / "database.db-wal").write_bytes(b"wal")

    captured = _copy_artifacts(database, tmp_path / "raw")

    assert [item["filename"] for item in captured["files"]] == [
        "database.db",
        "database.db-wal",
    ]
    assert (tmp_path / "raw/database.db").read_bytes() == b"database"
    assert (tmp_path / "raw/database.db-wal").read_bytes() == b"wal"


def test_replay_copy_fails_closed_when_source_changes(tmp_path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    database = raw / "database.db"
    database.write_bytes(b"before")
    expected = _artifact_manifest(raw)
    database.write_bytes(b"after")

    with pytest.raises(ValueError, match="modified"):
        _copy_verified(raw, tmp_path / "working", expected)


def test_replay_copy_fails_closed_when_sidecar_appears(tmp_path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "database.db").write_bytes(b"database")
    expected = _artifact_manifest(raw)
    (raw / "database.db-wal").write_bytes(b"wal")

    with pytest.raises(ValueError, match="modified"):
        _copy_verified(raw, tmp_path / "working", expected)


def test_replay_copy_is_byte_identical_and_keeps_pre_post_separate(tmp_path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "database.db").write_bytes(b"database")
    expected = _artifact_manifest(raw)

    copied = _copy_verified(raw, tmp_path / "working", expected)

    assert copied["files"][0]["sha256"] == hashlib.sha256(b"database").hexdigest()
    assert copied == _artifact_manifest(tmp_path / "working")


def test_unknown_sqlite_sidecar_fails_closed(tmp_path) -> None:
    database = tmp_path / "database.db"
    database.write_bytes(b"database")
    (tmp_path / "database.db-custom").write_bytes(b"unexpected")

    with pytest.raises(ValueError, match="unexpected SQLite sidecar"):
        _database_artifacts(database)


def test_initial_pair_sequence_is_extracted_from_mapper_log(tmp_path) -> None:
    log = tmp_path / "mapper.log"
    log.write_text(
        "Registering initial image pair #23 and #27\n"
        "Registering initial image pair #59 and #58\n",
        encoding="utf-8",
    )

    assert _initial_pairs(log) == [[23, 27], [59, 58]]


def test_changed_staged_input_fails_closed(tmp_path) -> None:
    image = tmp_path / "image.jpg"
    image.write_bytes(b"original")
    expected = {image.name: hashlib.sha256(b"original").hexdigest()}
    _verify_input_hashes(tmp_path, expected)
    image.write_bytes(b"changed")

    with pytest.raises(ValueError, match="input hashes"):
        _verify_input_hashes(tmp_path, expected)


def test_unexpected_staged_input_fails_closed(tmp_path) -> None:
    image = tmp_path / "image.jpg"
    image.write_bytes(b"original")
    expected = {image.name: hashlib.sha256(b"original").hexdigest()}
    (tmp_path / "unexpected.jpg").write_bytes(b"unexpected")

    with pytest.raises(ValueError, match="filenames"):
        _verify_input_hashes(tmp_path, expected)


def test_model_membership_normalization_ignores_directory_order() -> None:
    early = {"frame-1", "frame-2"}
    later = {"frame-3"}

    assert _normalized_models([later, early]) == [early, later]
