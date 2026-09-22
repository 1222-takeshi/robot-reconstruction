#!/usr/bin/env python3
"""Compare #63 COLMAP databases and replay mapper from a frozen database."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import struct
import subprocess
import sys
import time
from pathlib import Path

from scripts.analyze_colmap_view_graph import _image_pair, _read_model_images


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _blob_hash(value: bytes | None) -> str | None:
    return None if value is None else hashlib.sha256(value).hexdigest()


def _database_rows(database: Path, query: str) -> list[tuple[object, ...]]:
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        return connection.execute(query).fetchall()


def _image_map(database: Path) -> dict[int, tuple[str, int]]:
    return {
        image_id: (name, camera_id)
        for image_id, name, camera_id in _database_rows(
            database, "SELECT image_id, name, camera_id FROM images ORDER BY image_id"
        )
    }


def _pair_names(pair_id: int, images: dict[int, tuple[str, int]]) -> tuple[str, str]:
    first, second = _image_pair(pair_id)
    return tuple(sorted((images[first][0], images[second][0])))


def _compare_by_key(
    left: dict[object, object], right: dict[object, object]
) -> dict[str, object]:
    common = left.keys() & right.keys()
    changed = sorted(str(key) for key in common if left[key] != right[key])
    return {
        "left_count": len(left),
        "right_count": len(right),
        "identical_count": len(common) - len(changed),
        "changed_count": len(changed),
        "only_left_count": len(left.keys() - right.keys()),
        "only_right_count": len(right.keys() - left.keys()),
        "changed_examples": changed[:10],
        "only_left_examples": sorted(str(key) for key in left.keys() - right.keys())[
            :10
        ],
        "only_right_examples": sorted(str(key) for key in right.keys() - left.keys())[
            :10
        ],
    }


def _normalize_sql_value(value: object) -> object:
    return _blob_hash(value) if isinstance(value, bytes) else value


def _compare_auxiliary_table(
    left: Path, right: Path, table: str, key_count: int
) -> dict[str, object]:
    def records(database: Path) -> dict[tuple[object, ...], tuple[object, ...]]:
        rows = _database_rows(database, f"SELECT * FROM {table}")
        return {
            tuple(row[:key_count]): tuple(_normalize_sql_value(value) for value in row)
            for row in rows
        }

    return _compare_by_key(records(left), records(right))


def _max_keypoint_delta(left: bytes, right: bytes) -> float | None:
    if len(left) != len(right) or len(left) % 4:
        return None
    values_left = struct.unpack(f"<{len(left) // 4}f", left)
    values_right = struct.unpack(f"<{len(right) // 4}f", right)
    return max(abs(a - b) for a, b in zip(values_left, values_right, strict=True))


def _feature_records(database: Path, table: str) -> dict[str, dict[str, object]]:
    images = _image_map(database)
    columns = "image_id, rows, cols, data"
    if table == "descriptors":
        columns = "image_id, type, rows, cols, data"
    records = {}
    for row in _database_rows(database, f"SELECT {columns} FROM {table}"):
        image_id = int(row[0])
        offset = 2 if table == "descriptors" else 1
        records[images[image_id][0]] = {
            "image_id": image_id,
            "rows": int(row[offset]),
            "cols": int(row[offset + 1]),
            "blob_hash": _blob_hash(row[offset + 2]),
            "blob": row[offset + 2],
        }
    return records


def _compare_features(left: Path, right: Path, table: str) -> dict[str, object]:
    left_records = _feature_records(left, table)
    right_records = _feature_records(right, table)
    summary = _compare_by_key(
        {
            name: (
                record["image_id"],
                record["rows"],
                record["cols"],
                record["blob_hash"],
            )
            for name, record in left_records.items()
        },
        {
            name: (
                record["image_id"],
                record["rows"],
                record["cols"],
                record["blob_hash"],
            )
            for name, record in right_records.items()
        },
    )
    differing = [
        name
        for name in left_records.keys() & right_records.keys()
        if left_records[name]["blob_hash"] != right_records[name]["blob_hash"]
    ]
    summary["classification"] = (
        "none"
        if not differing
        else "numeric-or-binary"
        if table == "keypoints"
        else "binary-only"
    )
    if table == "keypoints" and differing:
        deltas = [
            _max_keypoint_delta(left_records[name]["blob"], right_records[name]["blob"])
            for name in differing
        ]
        summary["max_coordinate_difference"] = max(
            (delta for delta in deltas if delta is not None), default=None
        )
    return summary


def _pair_records(
    database: Path, table: str
) -> dict[tuple[str, str], dict[str, object]]:
    images = _image_map(database)
    columns = "pair_id, rows, cols, data"
    if table == "two_view_geometries":
        columns += ", config, F, E, H, qvec, tvec"
    result = {}
    for row in _database_rows(database, f"SELECT {columns} FROM {table}"):
        pair_id = int(row[0])
        record = {
            "pair_id": pair_id,
            "rows": int(row[1]),
            "cols": int(row[2]),
            "data_hash": _blob_hash(row[3]),
        }
        if table == "two_view_geometries":
            record.update(
                {
                    "config": int(row[4]),
                    "F_hash": _blob_hash(row[5]),
                    "E_hash": _blob_hash(row[6]),
                    "H_hash": _blob_hash(row[7]),
                    "qvec_hash": _blob_hash(row[8]),
                    "tvec_hash": _blob_hash(row[9]),
                }
            )
        result[_pair_names(pair_id, images)] = record
    return result


def _compare_pairs(left: Path, right: Path, table: str) -> dict[str, object]:
    left_records = _pair_records(left, table)
    right_records = _pair_records(right, table)

    def comparable(record: dict[str, object]) -> tuple[object, ...]:
        return tuple(record[key] for key in record if key != "pair_id")

    summary = _compare_by_key(
        {key: comparable(value) for key, value in left_records.items()},
        {key: comparable(value) for key, value in right_records.items()},
    )
    common = left_records.keys() & right_records.keys()
    summary["inlier_count_difference_count"] = sum(
        left_records[key]["rows"] != right_records[key]["rows"] for key in common
    )
    if table == "two_view_geometries":
        summary["config_difference_count"] = sum(
            left_records[key]["config"] != right_records[key]["config"]
            for key in common
        )
    return summary


def compare_databases(left: Path, right: Path) -> dict[str, object]:
    cameras = {
        row[0]: (row[1], row[2], row[3], _blob_hash(row[4]), row[5])
        for row in _database_rows(
            left,
            "SELECT camera_id, model, width, height, params, prior_focal_length FROM cameras",
        )
    }
    cameras_right = {
        row[0]: (row[1], row[2], row[3], _blob_hash(row[4]), row[5])
        for row in _database_rows(
            right,
            "SELECT camera_id, model, width, height, params, prior_focal_length FROM cameras",
        )
    }
    images = _image_map(left)
    images_right = _image_map(right)
    image_by_name = {
        name: (image_id, camera_id) for image_id, (name, camera_id) in images.items()
    }
    image_by_name_right = {
        name: (image_id, camera_id)
        for image_id, (name, camera_id) in images_right.items()
    }
    return {
        "database_sha256": {"run_1": _sha256(left), "run_2": _sha256(right)},
        "cameras": _compare_by_key(cameras, cameras_right),
        "images_by_name": _compare_by_key(image_by_name, image_by_name_right),
        "image_id_order_identical": list(images.items()) == list(images_right.items()),
        "rigs": _compare_auxiliary_table(left, right, "rigs", 1),
        "frames": _compare_auxiliary_table(left, right, "frames", 1),
        "frame_data": _compare_auxiliary_table(left, right, "frame_data", 4),
        "rig_sensors": _compare_auxiliary_table(left, right, "rig_sensors", 3),
        "pose_priors": _compare_auxiliary_table(left, right, "pose_priors", 1),
        "keypoints": _compare_features(left, right, "keypoints"),
        "descriptors": _compare_features(left, right, "descriptors"),
        "raw_matches": _compare_pairs(left, right, "matches"),
        "two_view_geometries": _compare_pairs(left, right, "two_view_geometries"),
    }


def _models(sparse: Path) -> list[set[str]]:
    return [
        set(_read_model_images(path / "images.bin"))
        for path in sorted(sparse.iterdir())
        if path.is_dir() and (path / "images.bin").is_file()
    ]


def _model_summary(
    models: list[set[str]], supplementary: set[str]
) -> dict[str, object]:
    overlaps = [
        sorted(first & second)
        for index, first in enumerate(models)
        for second in models[index + 1 :]
        if first & second
    ]
    return {
        "model_memberships": [sorted(model) for model in models],
        "model_sizes": sorted(len(model) for model in models),
        "unique_registered": len(set().union(*models)) if models else 0,
        "overlap_sets": overlaps,
        "frontier_membership": {
            name: [index for index, model in enumerate(models) if name in model]
            for name in (
                "frame_000038_t000020_500000.jpg",
                "frame_000039_t000021_000000.jpg",
                "frame_000040_t000021_500000.jpg",
            )
        },
        "supplementary_membership": {
            name: [index for index, model in enumerate(models) if name in model]
            for name in sorted(supplementary)
        },
    }


def _run_mapper(command: list[str], log: Path) -> float:
    started = time.perf_counter()
    with log.open("w", encoding="utf-8") as output:
        subprocess.run(command, check=True, stdout=output, stderr=subprocess.STDOUT)
    return time.perf_counter() - started


def replay_mapper(
    source_database: Path,
    image_path: Path,
    result: Path,
    colmap: Path,
    seed: int,
    supplementary: set[str],
) -> dict[str, object]:
    if result.exists():
        raise ValueError(f"result directory already exists: {result}")
    result.mkdir(parents=True)
    for suffix in ("-wal", "-shm"):
        if source_database.with_name(source_database.name + suffix).exists():
            raise ValueError("frozen source database has SQLite sidecar state")
    source_hash = _sha256(source_database)
    copies = []
    for index in (1, 2):
        replay = result / f"mapper-replay-{index}"
        replay.mkdir()
        database = replay / "database.db"
        shutil.copyfile(source_database, database)
        copies.append(database)
    copy_hashes = [_sha256(path) for path in copies]
    if copy_hashes != [source_hash, source_hash]:
        raise ValueError("frozen database copies are not byte-identical")
    summaries = []
    for index, database in enumerate(copies, start=1):
        replay = result / f"mapper-replay-{index}"
        sparse = replay / "sparse"
        sparse.mkdir()
        command = [
            str(colmap),
            "mapper",
            "--default_random_seed",
            str(seed),
            "--database_path",
            str(database),
            "--image_path",
            str(image_path),
            "--output_path",
            str(sparse),
            "--Mapper.multiple_models",
            "1",
            "--Mapper.ba_refine_focal_length",
            "1",
            "--Mapper.ba_refine_principal_point",
            "0",
            "--Mapper.ba_refine_extra_params",
            "1",
            "--Mapper.random_seed",
            str(seed),
        ]
        elapsed = _run_mapper(command, replay / "mapper.log")
        summaries.append(
            {
                "database_sha256_before_mapping": copy_hashes[index - 1],
                "database_sha256_after_mapping": _sha256(database),
                "runtime_seconds": elapsed,
                "command": command,
                **_model_summary(_models(sparse), supplementary),
            }
        )
    if _sha256(source_database) != source_hash:
        raise ValueError("source database changed during mapper replay")
    return {"source_database_sha256": source_hash, "replays": summaries}


def run(args: argparse.Namespace) -> dict[str, object]:
    if args.output.exists():
        raise ValueError(f"output directory already exists: {args.output}")
    run_1 = json.loads(args.run_1_summary.read_text(encoding="utf-8"))
    run_2 = json.loads(args.run_2_summary.read_text(encoding="utf-8"))
    hashes_1 = run_1["input_content_hashes"]
    hashes_2 = run_2["input_content_hashes"]
    chain = json.loads(args.chain_config.read_text(encoding="utf-8"))
    supplementary = {item["filename"] for item in chain["supplementary_frames"]}
    if not supplementary <= set(hashes_1):
        raise ValueError("v4 supplementary images are absent from Run 1 input")
    result = {
        "inputs": {
            "run_1_count": len(hashes_1),
            "run_2_count": len(hashes_2),
            "filename_sets_identical": set(hashes_1) == set(hashes_2),
            "content_hash_maps_identical": hashes_1 == hashes_2,
            "run_1_seed": run_1["random_seed"],
            "run_2_seed": run_2["random_seed"],
        },
        "database_comparison": compare_databases(
            args.run_1_database, args.run_2_database
        ),
        "mapper_replay": replay_mapper(
            args.run_1_database,
            args.image_path,
            args.output,
            args.colmap,
            args.seed,
            supplementary,
        ),
    }
    (args.output / "comparison.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-1-summary", required=True, type=Path)
    parser.add_argument("--run-2-summary", required=True, type=Path)
    parser.add_argument("--run-1-database", required=True, type=Path)
    parser.add_argument("--run-2-database", required=True, type=Path)
    parser.add_argument("--chain-config", required=True, type=Path)
    parser.add_argument("--image-path", required=True, type=Path)
    parser.add_argument("--colmap", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--database-comparison-output",
        type=Path,
        help="write only the read-only database semantic comparison; do not replay mapper",
    )
    parser.add_argument("--seed", type=int, default=20260921)
    args = parser.parse_args(argv)
    try:
        if args.database_comparison_output is not None:
            if args.database_comparison_output.exists():
                raise ValueError(
                    "database comparison output already exists: "
                    f"{args.database_comparison_output}"
                )
            args.database_comparison_output.write_text(
                json.dumps(
                    compare_databases(args.run_1_database, args.run_2_database),
                    indent=2,
                )
                + "\n"
            )
        elif args.output is not None:
            run(args)
        else:
            raise ValueError(
                "one of --output or --database-comparison-output is required"
            )
    except (
        OSError,
        ValueError,
        sqlite3.Error,
        struct.error,
        subprocess.CalledProcessError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
