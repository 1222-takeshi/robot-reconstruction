from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import run_colmap_sparse
from scripts.run_colmap_sparse import materialize_selected_frames, verify_staged_frames


def _session_and_selection(tmp_path: Path) -> tuple[Path, Path]:
    session = tmp_path / "main-front" / "photogrammetry-v1"
    frames = session / "frames"
    frames.mkdir(parents=True)
    entries = []
    for index, decision in enumerate(("keep", "reject", "keep"), start=1):
        filename = f"frames/frame_{index:06d}.jpg"
        (session / filename).write_bytes(f"frame-{index}".encode())
        entries.append(
            {
                "frame": filename,
                "timestamp_seconds": float(index),
                "decision": decision,
                "reason": None,
            }
        )
    (session / "metadata.json").write_text(
        json.dumps(
            {
                "frame_count": 3,
                "source": {"filename": "IMG_2077.MOV"},
                "frames": [
                    {
                        "filename": item["frame"],
                        "timestamp_seconds": item["timestamp_seconds"],
                    }
                    for item in entries
                ],
            }
        )
    )
    selection = tmp_path / "selection.json"
    selection.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "session": "main-front",
                "source_filename": "IMG_2077.MOV",
                "frames": entries,
            }
        )
    )
    return session, selection


def test_materialization_uses_exact_keep_set_as_symlinks(tmp_path: Path) -> None:
    session, selection = _session_and_selection(tmp_path)
    source_hashes = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (session / "frames").iterdir()
    }
    stage = tmp_path / "stage"
    records = materialize_selected_frames(session, selection, stage)
    assert {path.name for path in stage.iterdir()} == {
        "frame_000001.jpg",
        "frame_000003.jpg",
    }
    assert all(path.is_symlink() for path in stage.iterdir())
    assert [record["filename"] for record in records] == [
        "frame_000001.jpg",
        "frame_000003.jpg",
    ]
    assert source_hashes == {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (session / "frames").iterdir()
    }
    verify_staged_frames(session, selection, stage)


def test_verification_rejects_mixed_or_rejected_frame(tmp_path: Path) -> None:
    session, selection = _session_and_selection(tmp_path)
    stage = tmp_path / "stage"
    materialize_selected_frames(session, selection, stage)
    (stage / "frame_000002.jpg").symlink_to(
        (session / "frames/frame_000002.jpg").resolve()
    )
    with pytest.raises(ValueError, match="exactly match"):
        verify_staged_frames(session, selection, stage)


def test_verification_rejects_extra_directory_and_changed_source(
    tmp_path: Path,
) -> None:
    session, selection = _session_and_selection(tmp_path)
    stage = tmp_path / "stage"
    records = materialize_selected_frames(session, selection, stage)
    (stage / "unexpected").mkdir()
    with pytest.raises(ValueError, match="exactly match"):
        verify_staged_frames(session, selection, stage, records)
    (stage / "unexpected").rmdir()
    (session / "frames/frame_000001.jpg").write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed during run"):
        verify_staged_frames(session, selection, stage, records)


def test_run_baseline_records_full_runtime_and_model_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, selection = _session_and_selection(tmp_path)
    result = tmp_path / "result"

    def fake_run(command: list[str]) -> float:
        if command[1] == "mapper":
            output = Path(command[command.index("--output_path") + 1]) / "0"
            output.mkdir()
            (output / "cameras.bin").write_bytes(b"camera")
        return 0.1

    def fake_subprocess_run(*args: object, **kwargs: object) -> None:
        output = kwargs.get("stdout")
        if output is not None:
            output.write("Registered images: 2\n")  # type: ignore[union-attr]

    monkeypatch.setattr(run_colmap_sparse, "_run", fake_run)
    monkeypatch.setattr(run_colmap_sparse.subprocess, "run", fake_subprocess_run)
    summary = run_colmap_sparse.run_baseline(
        SimpleNamespace(
            session_dir=session,
            selection=selection,
            result_dir=result,
            colmap=Path("colmap"),
            random_seed=20260921,
        )
    )
    assert summary["selected_images"] == 2
    assert summary["runtime_seconds"]["core_sparse_pipeline"] == pytest.approx(0.3)  # type: ignore[index]
    assert summary["runtime_seconds"]["total"] >= 0  # type: ignore[index]
    assert summary["random_seed"] == 20260921
    assert "--Mapper.random_seed" in summary["commands"]["mapper"]  # type: ignore[index]
    assert (result / "sparse/0/model-analyzer.txt").is_file()
    assert (result / "sparse/0/sparse.ply").parent.is_dir()
