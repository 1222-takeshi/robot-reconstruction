#!/usr/bin/env python3
"""Frozen M10-07 RGB-only COLMAP adapter.

The adapter is intentionally conservative: all inputs and choices are pinned by
the protocol, sparse models are selected mechanically, and every terminal state
is written before an exception is re-raised.  The small parsing helpers are
also useful for inspecting a COLMAP run without invoking COLMAP.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import platform
import re
import resource
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import m10_common as common
from scripts import m10_evaluate as evaluator

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs/m10-07-colmap-rgb-only-v1.json"
PROTOCOL_SHA256 = "eb17356c8f1da5be68871254e540a3f05130b1d6fa30e3f05c8472661cd9e565"
TIERS = ("large", "medium", "small")
TIER_FRAMES = {"large": 64, "medium": 32, "small": 16}
AXIS = np.diag([1.0, -1.0, -1.0, 1.0])
DB_USER_VERSION = 4000100


def protocol_config(path: Path = PROTOCOL) -> dict:
    if common.sha256_file(path) != PROTOCOL_SHA256:
        raise ValueError("frozen M10-07 protocol changed unexpectedly")
    value = common.load_json(path)
    if value.get("version") != "m10-07-colmap-rgb-only-v1":
        raise ValueError("unsupported COLMAP protocol")
    for key in ("executable", "source"):
        value["upstream"][key] = str(Path(value["upstream"][key]).expanduser())
    return value


def tier_indices(frozen: dict, capture: str, tier: str) -> list[int]:
    if tier not in TIER_FRAMES or capture not in frozen["captures"]:
        raise ValueError("unknown capture or tier")
    indices = list(
        frozen["captures"][capture]["view_selection"]["tiers"][tier]["frame_indices"]
    )
    if len(indices) != TIER_FRAMES[tier] or indices != sorted(set(indices)):
        raise ValueError("invalid frozen tier")
    return indices


def qvec_to_rotation(qvec: Any) -> np.ndarray:
    """COLMAP scalar-first quaternion (w,x,y,z), world-to-camera rotation."""
    q = np.asarray(qvec, dtype=np.float64).reshape(-1)
    norm = np.linalg.norm(q)
    if (
        q.size != 4
        or not np.isfinite(q).all()
        or norm < 1e-12
        or abs(norm - 1.0) > 1e-6
    ):
        raise ValueError("invalid COLMAP qvec")
    w, x, y, z = q / np.linalg.norm(q)
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def colmap_pose_to_m10(qvec: Any, tvec: Any) -> np.ndarray:
    """Convert COLMAP w2c pose to M10 ARKit camera axes, preserving world points."""
    r = qvec_to_rotation(qvec)
    t = np.asarray(tvec, dtype=np.float64).reshape(-1)
    if t.size != 3 or not np.isfinite(t).all():
        raise ValueError("invalid COLMAP tvec")
    out = np.eye(4)
    out[:3, :3] = r.T
    out[:3, 3] = -r.T @ t
    return out @ AXIS


def parse_images_text(path: Path) -> dict[int, dict]:
    """Read images.txt and return image_id -> pose/name/2D observations."""
    lines = path.read_text(encoding="utf-8").splitlines()
    rows: dict[int, dict] = {}
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) < 10:
            raise ValueError("malformed images.txt pose line")
        image_id = int(fields[0])
        if image_id in rows:
            raise ValueError("duplicate image ID")
        camera_id, name = int(fields[8]), fields[9]
        points = []
        if (
            i < len(lines)
            and lines[i].strip()
            and not lines[i].lstrip().startswith("#")
        ):
            values = lines[i].split()
            i += 1
            if len(values) % 3:
                raise ValueError("malformed images.txt observations")
            points = [
                (float(values[j]), float(values[j + 1]), int(values[j + 2]))
                for j in range(0, len(values), 3)
            ]
        rows[image_id] = {"image_id": image_id, "qvec": [*map(float, fields[1:5])]}
        rows[image_id].update(
            tvec=[*map(float, fields[5:8])],
            camera_id=camera_id,
            name=name,
            points2d=points,
        )
    return rows


def parse_model_images(path: Path) -> dict[int, dict]:
    """Alias retained for callers that use the COLMAP model terminology."""
    return parse_images_text(path)


def registered_mapping(
    images: dict[int, dict], frame_indices: list[int]
) -> dict[int, dict]:
    expected = set(frame_indices)
    mapped: dict[int, dict] = {}
    for image in images.values():
        stem = Path(image["name"]).stem
        if not stem.isdigit():
            raise ValueError(f"unexpected COLMAP image basename {image['name']}")
        frame = int(stem)
        if frame not in expected:
            raise ValueError(f"COLMAP image outside frozen tier: {image['name']}")
        if frame in expected:
            if frame in mapped:
                raise ValueError(f"duplicate registered frame {frame}")
            mapped[frame] = image
    return dict(sorted(mapped.items()))


def select_model(models: list[dict]) -> dict:
    if not models:
        raise ValueError("no sparse models")
    return min(
        models, key=lambda m: (-int(m.get("registered_count", 0)), int(m["index"]))
    )


def sparse_prerequisite(
    *, mapper_exit: int, registered_count: int, tier_count: int, centres: np.ndarray
) -> tuple[bool, str]:
    need = math.ceil(0.9 * tier_count)
    if mapper_exit != 0:
        return False, "MAPPER_NONZERO"
    if registered_count < need:
        return False, "SPARSE_PREREQUISITE"
    c = np.asarray(centres, dtype=np.float64)
    if c.ndim != 2 or c.shape[0] < 3 or c.shape[1] != 3 or not np.isfinite(c).all():
        return False, "SPARSE_PREREQUISITE"
    s = np.linalg.svd(c - c.mean(axis=0), compute_uv=False)
    if s[0] <= 0 or s[1] / s[0] < 1e-3:
        return False, "SPARSE_PREREQUISITE"
    return True, "OK"


def database_schema(path: Path) -> dict:
    """Check a fresh COLMAP DB; old databases and migrations are rejected."""
    with sqlite3.connect(path) as db:
        version = int(db.execute("PRAGMA user_version").fetchone()[0])
        tables = {
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        column_sets = {
            name: {row[1] for row in db.execute(f"PRAGMA table_info({name})")}
            for name in ("cameras", "images", "frames", "two_view_geometries")
        }
        expected_columns = {
            "cameras": {"camera_id", "model", "width", "height", "params"},
            "images": {"image_id", "name", "camera_id"},
            "frames": {"frame_id", "rig_id"},
            "two_view_geometries": {
                "pair_id",
                "rows",
                "cols",
                "data",
                "F",
                "E",
                "H",
                "qvec",
                "tvec",
            },
        }
        if any(
            not cols <= column_sets[name] for name, cols in expected_columns.items()
        ):
            raise ValueError("COLMAP database schema columns differ")
        sql = db.execute(
            "SELECT type,name,sql FROM sqlite_master ORDER BY type,name"
        ).fetchall()
        journal = db.execute("PRAGMA journal_mode").fetchone()[0]
        details = {
            name: {
                "columns": db.execute(f"PRAGMA table_info({name})").fetchall(),
                "indexes": db.execute(f"PRAGMA index_list({name})").fetchall(),
                "foreign_keys": db.execute(
                    f"PRAGMA foreign_key_list({name})"
                ).fetchall(),
            }
            for name in sorted(tables)
            if not name.startswith("sqlite_")
        }
    required = {
        "cameras",
        "images",
        "keypoints",
        "descriptors",
        "matches",
        "two_view_geometries",
        "rigs",
        "frames",
    }
    if version != DB_USER_VERSION or not required <= tables:
        raise ValueError(
            "COLMAP database schema/version is not the frozen fresh schema"
        )
    return {
        "user_version": version,
        "tables": sorted(tables),
        "schema_sql_sha256": common.sha256_bytes(common.dump_json(sql).encode()),
        "schema_details": details,
        "journal_mode": journal,
        "sidecars": {
            suffix: Path(str(path) + suffix).exists()
            for suffix in ("-wal", "-shm", "-journal")
        },
    }


def candidate_artifact(run_dir: Path, name: str) -> dict:
    p = run_dir / name
    if not p.is_file():
        raise ValueError(f"missing artifact {name}")
    return {"path": name, "sha256": common.sha256_file(p)}


def unavailable(reason: str) -> dict:
    return {"unavailable": reason}


def build_candidate(
    *,
    capture: dict,
    capture_key: str,
    tier: str,
    variant: str,
    run_dir: Path,
    registered: list[int],
    status: str = "COMPLETED",
    artifacts: dict | None = None,
    notes: str = "",
) -> dict:
    indices = list(capture["view_selection"]["tiers"][tier]["frame_indices"])
    if registered != sorted(set(registered)) or not set(registered) <= set(indices):
        raise ValueError("invalid registered frame mapping")
    artifacts = artifacts or {}
    all_artifacts = {
        n: artifacts.get(n, unavailable("not produced")) for n in evaluator.ARTIFACTS
    }
    runtime = {
        "wall_clock_s": unavailable("not recorded"),
        "gpu_time_s": unavailable("not recorded"),
        "peak_vram_mb": unavailable("not recorded"),
        "peak_cpu_ram_mb": unavailable("not recorded"),
    }
    return {
        "contract_version": "m10-candidate-v1",
        "candidate_id": f"{capture['label']}-candidate/colmap-sift-mvs/{tier}/{variant}",
        "method": {
            "name": "colmap-sift-mvs",
            "version": "4.0.1",
            "commit": "17cb850372452b8a662ab26173c390ee612a970d",
        },
        "model": unavailable("classical COLMAP; no learned model"),
        "capture": {
            k: capture[k] for k in ("label", "session_uuid", "package_digest_sha256")
        }
        | {"key": capture_key},
        "input": {"tier": tier, "frame_indices": indices},
        "command": unavailable("recorded in run ledger"),
        "seed": 0,
        "environment": {
            "protocol_sha256": PROTOCOL_SHA256,
            "python": platform.python_version(),
        },
        "status": status,
        "scale_class": "ARBITRARY_SCALE",
        "coordinate_frame": "CANDIDATE_LOCAL",
        "runtime": runtime,
        "artifacts": all_artifacts,
        "registered_frame_indices": registered,
        "notes": notes,
    }


def write_failure(
    run_dir: Path, *, status: str, category: str, error: str, **extra: Any
) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    record = {
        "status": status,
        "category": category,
        "error": error,
        "runtime": extra,
        "terminal": True,
    }
    path = run_dir / "failure.json"
    if path.exists():
        raise RuntimeError("failure record is immutable")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    try:
        os.write(fd, common.dump_json(record).encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    return path


def reserve_ledger(path: Path, key: str) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        fh.seek(0)
        value = json.loads(fh.read() or '{"records": []}')
        if any(r.get("key") == key for r in value["records"]):
            raise RuntimeError("duplicate execution refused")
        value["records"].append(
            {"key": key, "status": "RUNNING", "created": time.time()}
        )
        fh.seek(0)
        fh.truncate()
        fh.write(common.dump_json(value))
        fh.flush()
        os.fsync(fh.fileno())
        fcntl.flock(fh, fcntl.LOCK_UN)
    return value


CANONICAL_ORDER = (
    "capture-a/primary",
    "capture-a/rerun",
    "capture-b/primary",
    "capture-b/rerun",
)


def record_ledger(path: Path, key: str, status: str, **payload: Any) -> dict:
    """Append one terminal record, enforcing the frozen four-run order."""
    if key not in CANONICAL_ORDER:
        raise ValueError("execution key is not canonical")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        fh.seek(0)
        value = json.loads(fh.read() or '{"records": []}')
        records = value.setdefault("records", [])
        if any(r.get("key") == key for r in records):
            raise RuntimeError("duplicate execution refused")
        expected = (
            CANONICAL_ORDER[len(records)]
            if len(records) < len(CANONICAL_ORDER)
            else None
        )
        if expected != key:
            raise RuntimeError(f"canonical execution order expected {expected}")
        row = {"key": key, "status": status, "terminal": True, **payload}
        records.append(row)
        fh.seek(0)
        fh.truncate()
        fh.write(common.dump_json(value))
        fh.flush()
        os.fsync(fh.fileno())
        fcntl.flock(fh, fcntl.LOCK_UN)
    return value


BASE = ROOT / "results/m10/colmap-m10-07"
# Roadmap-authorized operational attempt 1; attempt 0 stays immutable at
# BASE/preflight. This changes output routing only, not scientific settings.
PREFLIGHT = BASE / "attempt-1/preflight"
PRECOMMIT = "fe4be23"


def immutable_json(path: Path, value: dict) -> None:
    with path.open("x", encoding="utf-8") as f:
        f.write(common.dump_json(value))
        f.flush()
        os.fsync(f.fileno())


class StageFailure(RuntimeError):
    def __init__(self, status: str, category: str):
        super().__init__(category)
        self.status = status
        self.category = category


def help_signature(stdout: bytes, stderr: bytes) -> str:
    """COLMAP help is on stderr; exclude only timestamped logging headers."""
    lines = (stdout + stderr).decode("utf-8").splitlines()
    normalized = "\n".join(
        line for line in lines if not re.match(r"^[IWEF]\d{8}", line)
    )
    if "--" not in normalized:
        raise ValueError("COLMAP help options missing")
    return common.sha256_bytes(normalized.encode())


def provenance(cfg: dict) -> dict:
    if (
        common.sha256_file(Path(cfg["upstream"]["executable"]))
        != cfg["upstream"]["sha256"]
    ):
        raise ValueError("COLMAP binary changed")
    source = Path(cfg["upstream"]["source"])
    if (
        subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=source, text=True
        ).strip()
        != cfg["upstream"]["commit"]
    ):
        raise ValueError("COLMAP source changed")
    if subprocess.check_output(
        ["git", "status", "--porcelain"], cwd=source, text=True
    ).strip():
        raise ValueError("COLMAP source not clean")
    if (
        subprocess.check_output(
            ["git", "remote", "get-url", "origin"], cwd=source, text=True
        ).strip()
        != "https://github.com/colmap/colmap.git"
    ):
        raise ValueError("COLMAP official origin changed")
    protected = {}
    for name in (
        "configs/m10-frozen-inputs-v1.json",
        "configs/m10-bakeoff-v1.json",
        "scripts/m10_common.py",
    ):
        pinned = subprocess.check_output(
            ["git", "show", f"{PRECOMMIT}:{name}"], cwd=ROOT
        )
        protected[name] = common.sha256_bytes(pinned)
        if common.sha256_file(ROOT / name) != protected[name]:
            raise ValueError("frozen input/contract/helper changed")
    for path, digest in cfg["frozen_hashes"].items():
        if common.sha256_file(ROOT / path) != digest:
            raise ValueError("frozen dependency changed: " + path)
    help_hashes = {}
    for stage in cfg["settings"]:
        proc = subprocess.run(
            [cfg["upstream"]["executable"], stage, "-h"],
            capture_output=True,
            check=True,
        )
        help_hashes[stage] = help_signature(proc.stdout, proc.stderr)
    linked = {}
    for line in subprocess.check_output(
        ["ldd", cfg["upstream"]["executable"]], text=True
    ).splitlines():
        if "not found" in line:
            raise ValueError("COLMAP shared library missing")
        fields = line.split()
        path = fields[2] if "=>" in fields else fields[0] if fields else ""
        if path.startswith("/") and Path(path).is_file():
            linked[path] = common.sha256_file(Path(path))
    return {
        "protocol_sha256": PROTOCOL_SHA256,
        "protocol_precommit": PRECOMMIT,
        "adapter_sha256": common.sha256_file(Path(__file__)),
        "execution_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "upstream": cfg["upstream"],
        "normalized_help_sha256": help_hashes,
        "protected_hashes": protected,
        "linked_library_sha256": linked,
        "device_environment": {
            key: os.environ.get(key, "UNSET")
            for key in ("CUDA_VISIBLE_DEVICES", "CUDA_DEVICE_ORDER", "LD_LIBRARY_PATH")
        },
        "python": platform.python_version(),
        "gpu": subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,uuid,driver_version,memory.total",
                "--format=csv,noheader",
            ],
            text=True,
        ).strip(),
    }


def process_rss_mib(pid: int) -> float:
    try:
        vals = Path(f"/proc/{pid}/status").read_text().splitlines()
        rss = next(float(x.split()[1]) / 1024 for x in vals if x.startswith("VmRSS:"))
        children = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
        return rss + sum(process_rss_mib(int(x)) for x in children)
    except (FileNotFoundError, StopIteration):
        return 0.0


def gpu_used_mib() -> float:
    values = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        text=True,
        timeout=5,
    ).splitlines()
    if len(values) != 1:
        raise ValueError("expected one GPU")
    return float(values[0])


def stage_command(cfg: dict, name: str, **paths: object) -> list[str]:
    return [
        cfg["upstream"]["executable"],
        name,
        "--default_random_seed",
        "0",
        *[
            part
            for key, value in (paths | cfg["settings"].get(name, {})).items()
            for part in (
                "--" + key,
                str(value.resolve() if isinstance(value, Path) else value),
            )
        ],
    ]


def kill_session(proc: subprocess.Popen) -> None:
    """A child that exited between poll and kill still gets a terminal record."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def run_stage(
    command: list[str],
    *,
    cwd: Path,
    timeout_s: int,
    log: Path,
    expected_exit_codes: tuple[int, ...] = (0,),
) -> dict:
    cfg = protocol_config()
    resources = cfg["resources"]
    record = {
        "command": command,
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sampling_interval_s": 0.5,
        "peak_gpu_total_mib": 0.0,
        "peak_cpu_rss_mib": 0.0,
    }
    started = time.monotonic()
    disk_sample_time = started - 5
    status = "SUCCESS"
    category = "OK"
    with log.open("x") as output:
        try:
            proc = subprocess.Popen(
                command,
                cwd=cwd,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                env=os.environ
                | {
                    "OMP_NUM_THREADS": "1",
                    "OPENBLAS_NUM_THREADS": "1",
                    "MKL_NUM_THREADS": "1",
                },
            )
        except OSError as exc:
            record.update(
                status="ERROR",
                category="LAUNCH_ERROR",
                error=repr(exc),
                wall_clock_s=time.monotonic() - started,
            )
            output.flush()
            record["log_sha256"] = common.sha256_file(log)
            immutable_json(log.with_suffix(".json"), record)
            raise StageFailure("ERROR", "LAUNCH_ERROR") from exc
        try:
            while True:
                record["peak_gpu_total_mib"] = max(
                    record["peak_gpu_total_mib"], gpu_used_mib()
                )
                record["peak_cpu_rss_mib"] = max(
                    record["peak_cpu_rss_mib"], process_rss_mib(proc.pid)
                )
                if (
                    record["peak_gpu_total_mib"] > resources["max_sampled_gpu_mib"]
                    or record["peak_cpu_rss_mib"] > resources["max_cpu_rss_mib"]
                ):
                    status, category = "SAFETY_LIMIT", "RESOURCE_SAFETY"
                    break
                if time.monotonic() - started > timeout_s:
                    status, category = "TIMEOUT", "STAGE_TIMEOUT"
                    break
                if shutil.disk_usage(cwd).free < resources["min_free_disk_gib"] * 2**30:
                    status, category = "ERROR", "STORAGE_HEADROOM"
                    break
                if time.monotonic() - disk_sample_time >= 5:
                    storage = sum(
                        p.stat().st_size
                        for p in BASE.rglob("*")
                        if p.is_file() and not p.is_symlink()
                    )
                    disk_sample_time = time.monotonic()
                    record["experiment_storage_bytes"] = storage
                    if storage > resources["storage_budget_gib"] * 2**30:
                        status, category = "ERROR", "STORAGE_BUDGET"
                        break
                if proc.poll() is not None:
                    break
                time.sleep(0.5)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            status, category = "ERROR", "MONITOR_ERROR"
            record["monitor_error"] = repr(exc)
            if proc.poll() is None:
                kill_session(proc)
            proc.wait()
        if status != "SUCCESS" and proc.poll() is None:
            kill_session(proc)
        rc = proc.wait()
    record.update(
        returncode=rc,
        wall_clock_s=time.monotonic() - started,
        log_sha256=common.sha256_file(log),
    )
    # Child maxrss is a high-water reading, not a sum of parent/child maxima.
    record["peak_cpu_rss_mib"] = max(
        record["peak_cpu_rss_mib"],
        resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024,
    )
    if (
        status == "SUCCESS"
        and record["peak_cpu_rss_mib"] > resources["max_cpu_rss_mib"]
    ):
        status, category = "SAFETY_LIMIT", "RESOURCE_SAFETY"
    if status == "SUCCESS" and rc not in expected_exit_codes:
        text = log.read_text(errors="replace").lower()
        status, category = (
            ("OOM", "OOM") if "out of memory" in text else ("ERROR", "NONZERO_EXIT")
        )
    record.update(status=status, category=category)
    immutable_json(log.with_suffix(".json"), record)
    if status != "SUCCESS":
        raise StageFailure(status, category)
    return record


def stage(
    cfg: dict, out: Path, name: str, *, preflight: bool = False, **paths: object
) -> dict:
    return run_stage(
        stage_command(cfg, name, **paths),
        cwd=out,
        timeout_s=cfg["resources"][
            "preflight_stage_timeout_s" if preflight else "canonical_stage_timeout_s"
        ],
        log=out / (name + ".log"),
    )


def stage_images(out: Path, capture: str, tier: str) -> list[int]:
    frozen = common.load_json(common.FROZEN_PATH)
    indices = tier_indices(frozen, capture, tier)
    dataset = ROOT / "results/m10/datasets" / capture
    manifest = common.load_json(dataset / "manifest.json")
    expected = frozen["captures"][capture]
    if (
        manifest["identity"]["session_uuid"] != expected["session_uuid"]
        or manifest["identity"]["package_digest_sha256"]
        != expected["package_digest_sha256"]
    ):
        raise ValueError("dataset identity changed")
    if (
        manifest["roi"] != expected["roi"]
        or manifest["view_selection"] != expected["view_selection"]
    ):
        raise ValueError("dataset contract changed")
    images = out / "images"
    images.mkdir()
    hashes = {}
    for i in indices:
        path = dataset / "rgb" / f"{i:06d}.jpg"
        relative = path.relative_to(dataset).as_posix()
        if common.sha256_file(path) != manifest["files"][relative]["sha256"]:
            raise ValueError("RGB hash mismatch")
        with Image.open(path) as im:
            tags = im.getexif()
            nested = tags.get_ifd(34665)
            if im.size != (1920, 1440) or any(
                k in tags or k in nested for k in (37386, 41989)
            ):
                raise ValueError("image size or EXIF focal provenance changed")
        (images / path.name).symlink_to(path.resolve())
        hashes[path.name] = common.sha256_file(path)
    (out / "image-list.txt").write_text("".join(f"{i:06d}.jpg\n" for i in indices))
    immutable_json(
        out / "input.json",
        {
            "capture": capture,
            "tier": tier,
            "frame_indices": indices,
            "rgb_sha256": hashes,
            "exif_focal_absent": True,
            "source_wh": [1920, 1440],
        },
    )
    return indices


def features_matches(cfg: dict, out: Path, *, preflight: bool) -> None:
    db = out / "database.db"
    stage(cfg, out, "database_creator", preflight=preflight, database_path=db)
    immutable_json(out / "database-schema.json", database_schema(db))
    stage(
        cfg,
        out,
        "feature_extractor",
        preflight=preflight,
        database_path=db,
        image_path=out / "images",
        image_list_path=out / "image-list.txt",
    )
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
        names = {x[0] for x in con.execute("SELECT name FROM images")}
        cameras = con.execute(
            "SELECT model,width,height,params FROM cameras"
        ).fetchall()
        if names != set((out / "image-list.txt").read_text().splitlines()):
            raise ValueError("database image membership changed")
        if len(cameras) != 1 or cameras[0][:3] != (2, 1920, 1440):
            raise ValueError("camera model changed")
        if not np.allclose(
            np.frombuffer(cameras[0][3], dtype=np.float64),
            [2304, 960, 720, 0],
            rtol=0,
            atol=1e-9,
        ):
            raise ValueError("unknown-focal initialization changed")
    if (
        "Creating SIFT GPU feature extractor"
        not in (out / "feature_extractor.log").read_text()
    ):
        raise ValueError("SIFT GPU execution not established")
    stage(cfg, out, "exhaustive_matcher", preflight=preflight, database_path=db)
    if (
        "Creating SIFT GPU feature matcher"
        not in (out / "exhaustive_matcher.log").read_text()
    ):
        raise ValueError("SIFT GPU matcher execution not established")


def synthetic_smoke(cfg: dict, out: Path) -> None:
    out.mkdir()
    images = out / "images"
    images.mkdir()
    texture = np.random.default_rng(0).integers(0, 256, (256, 256, 3), dtype=np.uint8)
    model = out / "synthetic-model"
    model.mkdir()
    xs, ys = np.meshgrid(np.linspace(-1, 1, 13), np.linspace(-1, 1, 13))
    points = np.column_stack([xs.ravel(), ys.ravel(), np.full(xs.size, 3.0)])
    lines = []
    for view in range(3):
        name = f"{view:06d}.jpg"
        Image.fromarray(np.roll(texture, -view * 10, axis=1)).save(images / name)
        c = 0.1171875 * view
        lines.append(f"{view + 1} 1 0 0 0 {-c} 0 0 1 {name}")
        obs = [
            f"{256 * (x - c) / z + 128} {256 * y / z + 128} {j + 1}"
            for j, (x, y, z) in enumerate(points)
        ]
        lines.append(" ".join(obs))
    (model / "cameras.txt").write_text("1 SIMPLE_RADIAL 256 256 256 128 128 0\n")
    (model / "images.txt").write_text("\n".join(lines) + "\n")
    (model / "points3D.txt").write_text(
        "".join(
            f"{j + 1} {x} {y} {z} 128 128 128 0 1 {j} 2 {j} 3 {j}\n"
            for j, (x, y, z) in enumerate(points)
        )
    )
    # Startup exercises official mapper without evaluating its synthetic output.
    db = out / "database.db"
    stage(cfg, out, "database_creator", preflight=True, database_path=db)
    database_schema(db)
    stage(
        cfg,
        out,
        "feature_extractor",
        preflight=True,
        database_path=db,
        image_path=images,
    )
    stage(cfg, out, "exhaustive_matcher", preflight=True, database_path=db)
    sparse = out / "sparse-startup"
    sparse.mkdir()
    # On this deliberately planar synthetic scene, no sparse model is an
    # expected operational rejection. Only this smoke accepts exit 1, and only
    # when the official mapper reached its known no-model terminal diagnostic.
    startup = run_stage(
        stage_command(
            cfg, "mapper", database_path=db, image_path=images, output_path=sparse
        ),
        cwd=out,
        timeout_s=900,
        log=out / "mapper.log",
        expected_exit_codes=(0, 1),
    )
    if (
        startup["returncode"] == 1
        and "Failed to create any sparse model" not in (out / "mapper.log").read_text()
    ):
        raise ValueError("synthetic mapper did not reach expected startup path")
    immutable_json(
        out / "mapper-startup.json",
        {
            "exit_code": startup["returncode"],
            "operational_startup": True,
            "not_canonical": True,
            "sparse_result": "NOT_RECONSTRUCTED"
            if startup["returncode"]
            else "UNINSPECTED",
        },
    )
    dense = out / "dense"
    stage(
        cfg,
        out,
        "image_undistorter",
        preflight=True,
        image_path=images,
        input_path=model,
        output_path=dense,
    )
    stage(cfg, out, "patch_match_stereo", preflight=True, workspace_path=dense)
    # Synthetic dense maps are not canonical geometry and are never inspected.


def preflight(out: Path, cfg: dict) -> dict:
    if out.resolve() != PREFLIGHT.resolve():
        raise ValueError("preflight root must be canonical experiment path")
    out.mkdir(parents=True, exist_ok=False)
    prov = provenance(cfg)
    immutable_json(out / "provenance.json", prov)
    synthetic_smoke(cfg, out / "synthetic")
    attempts = []
    for tier in TIERS:
        safe = True
        for capture in ("capture-a", "capture-b"):
            run = out / f"{tier}-{capture}"
            run.mkdir()
            immutable_json(
                run / "start.json", prov | {"tier": tier, "capture": capture}
            )
            try:
                stage_images(run, capture, tier)
                features_matches(cfg, run, preflight=True)
                terminal = {"status": "SUCCESS", "tier": tier, "capture": capture}
            except StageFailure as exc:
                terminal = {
                    "status": exc.status,
                    "category": exc.category,
                    "tier": tier,
                    "capture": capture,
                }
                immutable_json(run / "terminal.json", terminal)
                attempts.append(terminal)
                if exc.status == "TIMEOUT":
                    safe = False
                    break
                raise
            immutable_json(run / "terminal.json", terminal)
            attempts.append(terminal)
        if safe:
            selection = {
                "selected_tier": tier,
                "frames": TIER_FRAMES[tier],
                "attempts": attempts,
                "quality_blind": True,
                "provenance": prov,
            }
            immutable_json(out / "tier-selection.json", selection)
            return selection
    raise StageFailure("TIMEOUT", "NO_FEASIBLE_FROZEN_TIER")


def sparse_statistics(model: Path) -> dict:
    points = []
    for line in (model / "points3D.txt").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            x = line.split()
            points.append(float(x[7]))
    return {
        "sparse_point_count": len(points),
        "mean_reprojection_error_px": float(np.mean(points))
        if points
        else unavailable("no points"),
    }


def selected_tier_from_saved_records(directory: Path) -> str:
    """Selection is mechanical: consume immutable SUCCESS/TIMEOUT receipts."""
    for tier in TIERS:
        for capture in ("capture-a", "capture-b"):
            record = common.load_json(directory / f"{tier}-{capture}/terminal.json")
            if record.get("tier") != tier or record.get("capture") != capture:
                raise ValueError("preflight receipt identity mismatch")
            if record["status"] == "TIMEOUT":
                break
            if record["status"] != "SUCCESS":
                raise ValueError("preflight stop condition forbids tier selection")
        else:
            return tier
    raise ValueError("no jointly safe tier")


def camera_diagnostics(poses: np.ndarray) -> dict:
    centres = poses[:, :3, 3]
    centered = centres - centres.mean(axis=0)
    s = np.linalg.svd(centered, compute_uv=False)
    d = np.linalg.norm(centres[:, None, :] - centres[None, :, :], axis=-1)
    pairs = d[np.triu_indices(len(d), 1)]
    return {
        "singular_values": s.tolist(),
        "s1_s0": float(s[1] / s[0]) if s[0] > 0 else 0.0,
        "scene_scale": float(np.sqrt((centered**2).sum(axis=1).mean())),
        "baseline_min_median_max_native": np.quantile(pairs, [0, 0.5, 1]).tolist()
        if len(pairs)
        else [],
    }


def canonical(out: Path, cfg: dict, capture: str, role: str) -> dict:
    label = "A" if capture == "capture-a" else "B"
    if out.resolve() != (BASE / "canonical" / f"{label}-{role}").resolve():
        raise ValueError("noncanonical output root")
    selection = common.load_json(PREFLIGHT / "tier-selection.json")
    tier = selection["selected_tier"]
    if tier != selected_tier_from_saved_records(PREFLIGHT):
        raise ValueError("selected tier disagrees with saved resource receipts")
    if selection["provenance"]["protocol_sha256"] != PROTOCOL_SHA256:
        raise ValueError("preflight identity changed")
    ledger = BASE / "canonical/receipts"
    ledger.mkdir(parents=True, exist_ok=True)
    key = f"{capture}/{role}"
    idx = CANONICAL_ORDER.index(key)
    if out.exists() or (ledger / f"{idx}-RUNNING.json").exists():
        raise ValueError("canonical duplicate refused")
    for i in range(idx):
        prior = common.load_json(ledger / f"{i}-terminal.json")
        cap, prior_role = CANONICAL_ORDER[i].split("/")
        previous = (
            BASE
            / "canonical"
            / f"{'A' if cap == 'capture-a' else 'B'}-{prior_role}"
            / "candidate.json"
        )
        if (
            prior["capture"],
            prior["role"],
            prior["tier"],
            prior["protocol_sha256"],
        ) != (cap, prior_role, tier, PROTOCOL_SHA256):
            raise ValueError("previous receipt identity mismatch")
        if common.sha256_file(previous) != prior["candidate_sha256"]:
            raise ValueError("previous canonical evidence changed")
        if prior["category"] not in ("OK", "SPARSE_PREREQUISITE"):
            raise ValueError("previous infrastructure failure")
    if len(list(ledger.glob("*-RUNNING.json"))) != idx:
        raise ValueError("execution order or orphan receipt")
    prov = provenance(cfg)
    if selection["provenance"]["adapter_sha256"] != prov["adapter_sha256"]:
        raise ValueError("adapter changed after resource preflight")
    for key in (
        "upstream",
        "normalized_help_sha256",
        "protected_hashes",
        "linked_library_sha256",
        "gpu",
        "device_environment",
        "python",
    ):
        if selection["provenance"][key] != prov[key]:
            raise ValueError("environment identity changed after preflight: " + key)
    immutable_json(
        ledger / f"{idx}-RUNNING.json",
        prov | {"capture": capture, "role": role, "tier": tier},
    )
    out.mkdir()
    immutable_json(out / "provenance.json", prov)
    registered = []
    artifacts = {}
    category = "OK"
    status = "COMPLETED"
    stats = {}
    started = time.monotonic()
    try:
        indices = stage_images(out, capture, tier)
        features_matches(cfg, out, preflight=False)
        sparse = out / "sparse"
        sparse.mkdir()
        stage(
            cfg,
            out,
            "mapper",
            database_path=out / "database.db",
            image_path=out / "images",
            output_path=sparse,
        )
        models = []
        for directory in sorted(sparse.iterdir()):
            if directory.is_dir() and directory.name.isdigit():
                txt = out / f"model-{directory.name}-txt"
                txt.mkdir()
                run_stage(
                    stage_command(
                        cfg,
                        "model_converter",
                        input_path=directory,
                        output_path=txt,
                        output_type="TXT",
                    ),
                    cwd=out,
                    timeout_s=60,
                    log=out / f"convert-{directory.name}.log",
                )
                images = parse_images_text(txt / "images.txt")
                models.append(
                    {
                        "index": int(directory.name),
                        "registered_count": len(images),
                        "text": str(txt),
                        "binary": str(directory),
                    }
                )
        immutable_json(out / "models.json", {"models": models})
        if models:
            selected = select_model(models)
            txt = Path(selected["text"])
            mapped = registered_mapping(parse_images_text(txt / "images.txt"), indices)
            registered = list(mapped)
            poses = np.array(
                [colmap_pose_to_m10(x["qvec"], x["tvec"]) for x in mapped.values()]
            )
            (out / "poses.jsonl").write_text(
                "".join(
                    json.dumps({"frame_index": i, "camera_to_world": p.tolist()}) + "\n"
                    for i, p in zip(registered, poses, strict=True)
                )
            )
            artifacts["camera_poses"] = candidate_artifact(out, "poses.jsonl")
            stats = (
                sparse_statistics(txt)
                | camera_diagnostics(poses)
                | {
                    "registered_frame_indices": registered,
                    "selected_model_index": selected["index"],
                }
            )
            run_stage(
                stage_command(
                    cfg,
                    "model_converter",
                    input_path=selected["binary"],
                    output_path=out / "sparse_points.ply",
                    output_type="PLY",
                ),
                cwd=out,
                timeout_s=60,
                log=out / "convert-ply.log",
            )
            artifacts["sparse_points"] = candidate_artifact(out, "sparse_points.ply")
            eligible, _ = sparse_prerequisite(
                mapper_exit=0,
                registered_count=len(registered),
                tier_count=len(indices),
                centres=poses[:, :3, 3],
            )
        else:
            eligible = False
            stats = {
                "registered_frame_indices": [],
                "sparse_point_count": 0,
                "mean_reprojection_error_px": unavailable("no model"),
            }
        immutable_json(out / "sparse-statistics.json", stats)
        if not eligible:
            status, category = "FAILED", "SPARSE_PREREQUISITE"
            write_failure(
                out,
                status=status,
                category=category,
                error="normal mapper did not meet frozen dense prerequisite",
            )
        else:
            dense = out / "dense"
            stage(
                cfg,
                out,
                "image_undistorter",
                image_path=out / "images",
                input_path=selected["binary"],
                output_path=dense,
            )
            stage(cfg, out, "patch_match_stereo", workspace_path=dense)
            stage(
                cfg,
                out,
                "stereo_fusion",
                workspace_path=dense,
                output_path=out / "fused.ply",
            )
            artifacts["dense_points"] = candidate_artifact(out, "fused.ply")
    except StageFailure as exc:
        status = exc.status if exc.status in ("OOM", "TIMEOUT") else "FAILED"
        category = exc.category
        write_failure(out, status=status, category=category, error=str(exc))
    except (
        OSError,
        ValueError,
        RuntimeError,
        KeyError,
        sqlite3.Error,
        subprocess.SubprocessError,
    ) as exc:
        status, category = "FAILED", "ERROR"
        write_failure(out, status=status, category=category, error=repr(exc))
    stage_records = [
        common.load_json(p)
        for p in out.glob("*.json")
        if p.name
        not in (
            "input.json",
            "provenance.json",
            "models.json",
            "sparse-statistics.json",
            "failure.json",
        )
    ]
    runtime = {
        "wall_clock_s": time.monotonic() - started,
        "gpu_time_s": unavailable("GPU-only time not independently measured"),
        "peak_vram_mb": max(
            (x.get("peak_gpu_total_mib", 0) for x in stage_records), default=0
        ),
        "peak_cpu_ram_mb": max(
            (x.get("peak_cpu_rss_mib", 0) for x in stage_records), default=0
        ),
    }
    terminal = {
        "status": status,
        "category": category,
        "runtime": runtime,
        "statistics": stats,
        "stage_records": stage_records,
        "provenance": prov,
        "registered_frame_indices": registered,
    }
    immutable_json(out / "run.json", terminal)
    artifacts["logs"] = candidate_artifact(out, "run.json")
    frozen = common.load_json(common.FROZEN_PATH)
    candidate = build_candidate(
        capture=frozen["captures"][capture],
        capture_key=capture,
        tier=tier,
        variant=role,
        run_dir=out,
        registered=registered,
        status=status,
        artifacts=artifacts,
        notes="RGB-only; no sensor priors; official native geometry; dense prerequisite is not a quality guarantee",
    )
    candidate.update(runtime=runtime, command=" ".join(sys.argv), environment=prov)
    evaluator.validate_candidate(candidate, frozen)
    immutable_json(out / "candidate.json", candidate)
    immutable_json(
        ledger / f"{idx}-terminal.json",
        {
            "category": category,
            "candidate_sha256": common.sha256_file(out / "candidate.json"),
            "status": status,
            "capture": capture,
            "role": role,
            "tier": tier,
            "protocol_sha256": PROTOCOL_SHA256,
        },
    )
    return terminal


def compare_runs(primary: Path, rerun: Path) -> dict:
    a = common.load_json(primary / "run.json")
    b = common.load_json(rerun / "run.json")
    if (
        a["provenance"]["protocol_sha256"] != PROTOCOL_SHA256
        or b["provenance"]["protocol_sha256"] != PROTOCOL_SHA256
    ):
        raise ValueError("comparison protocol mismatch")
    result = {
        "equivalent": False,
        "same_registered_set": a["registered_frame_indices"]
        == b["registered_frame_indices"],
        "same_status_category": (a["status"], a["category"])
        == (b["status"], b["category"]),
    }
    if not result["same_registered_set"] or not result["same_status_category"]:
        return result
    stats_a = a["statistics"]
    stats_b = b["statistics"]
    tolerances = protocol_config()["reproducibility"]
    pa, pb = primary / "poses.jsonl", rerun / "poses.jsonl"
    if not pa.exists() or not pb.exists():
        result["equivalent"] = (
            a["category"] == b["category"] == "SPARSE_PREREQUISITE"
            and not a["registered_frame_indices"]
            and stats_a == stats_b
        )
        return result
    # Exact identity is stronger than bounded numeric equivalence, including
    # degenerate/empty scientific failures. Required artifacts must exist on
    # both sides; identical missing artifacts are never a success proof.
    required = ["poses.jsonl", "sparse_points.ply"]
    if a["status"] == "COMPLETED":
        required.append("fused.ply")
    exact_hashes = {}
    for name in required:
        if not (primary / name).is_file() or not (rerun / name).is_file():
            raise ValueError("required reproducibility artifact missing: " + name)
        exact_hashes[name] = {
            "primary": common.sha256_file(primary / name),
            "rerun": common.sha256_file(rerun / name),
        }
    if stats_a == stats_b and all(
        x["primary"] == x["rerun"] for x in exact_hashes.values()
    ):
        result.update(equivalent=True, byte_identical=True, hashes=exact_hashes)
        return result
    rows_a = [json.loads(x) for x in pa.read_text().splitlines()]
    rows_b = [json.loads(x) for x in pb.read_text().splitlines()]
    if [x["frame_index"] for x in rows_a] != [x["frame_index"] for x in rows_b]:
        return result
    poses_a = np.array([x["camera_to_world"] for x in rows_a])
    poses_b = np.array([x["camera_to_world"] for x in rows_b])
    centres_a = poses_a[:, :3, 3]
    centres_b = poses_b[:, :3, 3]
    scale, rot, translation, rms = common.similarity_fit(
        centres_b, centres_a, with_scale=True
    )
    scene = float(np.sqrt(((centres_a - centres_a.mean(0)) ** 2).sum(axis=1).mean()))
    max_diff = (
        float(
            np.linalg.norm(
                scale * centres_b @ rot.T + translation - centres_a, axis=1
            ).max()
        )
        / scene
    )
    aligned = rot @ poses_b[:, :3, :3]
    angles = np.degrees(
        np.arccos(
            np.clip(
                (
                    np.trace(
                        np.transpose(poses_a[:, :3, :3], (0, 2, 1)) @ aligned,
                        axis1=1,
                        axis2=2,
                    )
                    - 1
                )
                / 2,
                -1,
                1,
            )
        )
    )
    count_delta = abs(
        stats_a["sparse_point_count"] - stats_b["sparse_point_count"]
    ) / max(stats_a["sparse_point_count"], 1)
    errors = [
        stats_a["mean_reprojection_error_px"],
        stats_b["mean_reprojection_error_px"],
    ]
    error_delta = (
        abs(errors[0] - errors[1])
        if all(isinstance(x, (int, float)) for x in errors)
        else 0.0
    )
    measurements = {
        "centre_rms_scene_scale": rms / scene,
        "centre_max_scene_scale": max_diff,
        "rotation_max_deg": float(angles.max()),
        "sparse_point_count_relative": count_delta,
        "mean_reprojection_error_absolute_px": error_delta,
    }
    ok = (
        rms / scene <= tolerances["centre_rms_scene_scale_max"]
        and max_diff <= tolerances["centre_max_scene_scale_max"]
        and angles.max() <= tolerances["rotation_max_deg"]
        and count_delta <= tolerances["sparse_point_count_relative_max"]
        and error_delta <= tolerances["mean_reprojection_error_absolute_px_max"]
    )

    def occupancy(points: np.ndarray) -> set[tuple[int, int, int]]:
        return set(
            map(
                tuple,
                np.floor(
                    (points - centres_a.mean(0))
                    / (scene * tolerances["voxel_size_scene_scale"])
                ).astype(np.int64),
            )
        )

    if a["status"] == "COMPLETED":
        points_a = evaluator.read_ply(primary / "fused.ply")["vertices"]
        points_b = evaluator.read_ply(rerun / "fused.ply")["vertices"]
        va = occupancy(points_a)
        vb = occupancy(scale * points_b @ rot.T + translation)
        jaccard = len(va & vb) / max(len(va | vb), 1)
        measurements["dense_occupancy_jaccard"] = jaccard
        ok &= jaccard >= tolerances["dense_occupancy_jaccard_min"]
    hashes = {}
    for name in ("poses.jsonl", "sparse_points.ply", "fused.ply"):
        if (primary / name).is_file() and (rerun / name).is_file():
            hashes[name] = {
                "primary": common.sha256_file(primary / name),
                "rerun": common.sha256_file(rerun / name),
            }
    result.update(
        equivalent=bool(ok),
        measurements=measurements,
        hashes=hashes,
        byte_identical=bool(hashes)
        and all(x["primary"] == x["rerun"] for x in hashes.values()),
        alignment={
            "scale": scale,
            "rotation": rot.tolist(),
            "translation": translation.tolist(),
            "diagnostic_only": True,
        },
    )
    return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("preflight", "run", "compare"))
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--capture", choices=("capture-a", "capture-b"))
    p.add_argument("--role", choices=("primary", "rerun"))
    p.add_argument("--primary", type=Path)
    p.add_argument("--rerun", type=Path)
    args = p.parse_args(argv)
    args.out = args.out.resolve()
    if args.action != "compare" and args.out.exists():
        print("Existing attempt refused; evidence unchanged", file=sys.stderr)
        return 1
    cfg = protocol_config()
    if args.action == "compare":
        value = compare_runs(args.primary, args.rerun)
        immutable_json(args.out, value)
        print(json.dumps(value))
        return 0 if value["equivalent"] else 1
    with open("/tmp/robot-reconstruction-heavy.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            if args.action == "preflight":
                value = preflight(args.out, cfg)
            else:
                if not args.capture or not args.role:
                    raise ValueError("run requires capture/role")
                value = canonical(args.out, cfg, args.capture, args.role)
            print(
                json.dumps(
                    {
                        k: value[k]
                        for k in ("selected_tier", "frames", "status", "category")
                        if k in value
                    }
                )
            )
            return (
                0 if value.get("category", "OK") in ("OK", "SPARSE_PREREQUISITE") else 1
            )
        except (
            OSError,
            ValueError,
            RuntimeError,
            KeyError,
            sqlite3.Error,
            subprocess.SubprocessError,
        ) as exc:
            if (
                args.out.is_dir()
                and not (args.out / "failure.json").exists()
                and not (args.out / "candidate.json").exists()
            ):
                write_failure(
                    args.out,
                    status=getattr(exc, "status", "FAILED"),
                    category=getattr(exc, "category", "ERROR"),
                    error=repr(exc),
                )
            print(repr(exc), file=sys.stderr)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
