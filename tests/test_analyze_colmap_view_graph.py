from __future__ import annotations

import json
import sqlite3
import struct
from pathlib import Path

from scripts.analyze_colmap_view_graph import MAX_IMAGE_ID, analyze


def _pair(first: int, second: int) -> int:
    return MAX_IMAGE_ID * first + second


def _model(path: Path, names: list[str]) -> None:
    path.mkdir()
    with (path / "images.bin").open("wb") as output:
        output.write(struct.pack("<Q", len(names)))
        for index, name in enumerate(names, start=1):
            output.write(struct.pack("<I7dI", index, *(0.0,) * 7, 1))
            output.write(name.encode() + b"\0")
            output.write(struct.pack("<Q", 0))


def test_analyze_uses_only_positive_inlier_geometries(tmp_path: Path) -> None:
    selection = tmp_path / "selection.json"
    selection.write_text(
        json.dumps(
            {
                "frames": [
                    {
                        "frame": f"frames/f{i}.jpg",
                        "timestamp_seconds": float(i),
                        "decision": "keep",
                    }
                    for i in range(1, 4)
                ]
            }
        )
    )
    database = tmp_path / "database.db"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE images(image_id INTEGER PRIMARY KEY, name TEXT)"
        )
        connection.execute(
            "CREATE TABLE two_view_geometries(pair_id INTEGER PRIMARY KEY, rows INTEGER)"
        )
        connection.executemany(
            "INSERT INTO images VALUES(?, ?)",
            [(1, "f1.jpg"), (2, "f2.jpg"), (3, "f3.jpg")],
        )
        connection.executemany(
            "INSERT INTO two_view_geometries VALUES(?, ?)",
            [(_pair(1, 2), 20), (_pair(2, 3), 5), (_pair(1, 3), 0)],
        )
    models = [tmp_path / str(index) for index in range(3)]
    _model(models[0], ["f1.jpg"])
    _model(models[1], ["f2.jpg"])
    _model(models[2], ["f3.jpg"])
    result = analyze(database, selection, models)
    assert result["edge_count"] == 2
    assert result["isolated_images"] == []
    assert result["components"][0]["image_names"] == ["f1.jpg", "f2.jpg", "f3.jpg"]
    assert result["inlier_statistics"] == {
        "minimum": 5,
        "maximum": 20,
        "mean": 12.5,
        "median": 12.5,
    }
    assert result["cross_model_edges"][0]["strongest_edges"][0]["inliers"] == 20
    assert result["registered_image_names"] == ["f1.jpg", "f2.jpg", "f3.jpg"]
    assert result["unregistered_images"] == []


def test_cross_model_edges_exclude_shared_image_internal_edges(tmp_path: Path) -> None:
    selection = tmp_path / "selection.json"
    selection.write_text(
        json.dumps(
            {
                "frames": [
                    {
                        "frame": f"frames/f{i}.jpg",
                        "timestamp_seconds": float(i),
                        "decision": "keep",
                    }
                    for i in range(1, 5)
                ]
            }
        )
    )
    database = tmp_path / "database.db"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE images(image_id INTEGER PRIMARY KEY, name TEXT)"
        )
        connection.execute(
            "CREATE TABLE two_view_geometries(pair_id INTEGER PRIMARY KEY, rows INTEGER)"
        )
        connection.executemany(
            "INSERT INTO images VALUES(?, ?)",
            [(1, "f1.jpg"), (2, "f2.jpg"), (3, "f3.jpg"), (4, "f4.jpg")],
        )
        connection.executemany(
            "INSERT INTO two_view_geometries VALUES(?, ?)",
            [
                (_pair(1, 2), 20),
                (_pair(2, 3), 100),
                (_pair(3, 4), 10),
                (_pair(1, 4), 5),
            ],
        )
    models = [tmp_path / str(index) for index in range(3)]
    _model(models[0], ["f1.jpg"])
    _model(models[1], ["f1.jpg", "f2.jpg", "f3.jpg"])
    _model(models[2], ["f2.jpg", "f3.jpg", "f4.jpg"])
    result = analyze(database, selection, models)
    model_one_two = result["cross_model_edges"][2]
    assert model_one_two["shared_image_count"] == 2
    assert model_one_two["shared_internal_edge_count"] == 1
    assert model_one_two["edge_count"] == 3
    assert model_one_two["unique_to_unique_edge_count"] == 1
    assert model_one_two["strongest_edges"][0]["images"] == ["f1.jpg", "f2.jpg"]
    assert model_one_two["strongest_unique_to_unique_edges"] == [
        {"images": ["f1.jpg", "f4.jpg"], "inliers": 5}
    ]
    assert result["pairwise_model_overlaps"][2] == {
        "models": [1, 2],
        "common_image_names": ["f2.jpg", "f3.jpg"],
        "unique_first_image_names": ["f1.jpg"],
        "unique_second_image_names": ["f4.jpg"],
    }


def test_analyze_reports_an_empty_verified_graph(tmp_path: Path) -> None:
    selection = tmp_path / "selection.json"
    selection.write_text(
        json.dumps(
            {
                "frames": [
                    {
                        "frame": f"frames/f{i}.jpg",
                        "timestamp_seconds": float(i),
                        "decision": "keep",
                    }
                    for i in range(1, 3)
                ]
            }
        )
    )
    database = tmp_path / "database.db"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE images(image_id INTEGER PRIMARY KEY, name TEXT)"
        )
        connection.execute(
            "CREATE TABLE two_view_geometries(pair_id INTEGER PRIMARY KEY, rows INTEGER)"
        )
        connection.executemany(
            "INSERT INTO images VALUES(?, ?)", [(1, "f1.jpg"), (2, "f2.jpg")]
        )
        connection.execute(
            "INSERT INTO two_view_geometries VALUES(?, ?)", (_pair(1, 2), 0)
        )
    models = [tmp_path / str(index) for index in range(3)]
    for model in models:
        _model(model, [])
    result = analyze(database, selection, models)
    assert result["edge_count"] == 0
    assert [component["image_names"] for component in result["components"]] == [
        ["f1.jpg"],
        ["f2.jpg"],
    ]
    assert result["isolated_images"] == ["f1.jpg", "f2.jpg"]
    assert result["inlier_statistics"] == {
        "minimum": None,
        "maximum": None,
        "mean": None,
        "median": None,
    }
