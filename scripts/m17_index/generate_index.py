"""Generate a deterministic index of the existing M17 records."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCUMENT_PATTERNS = (
    "docs/m16-02-results",
    "docs/m17-01-input-pack",
    "docs/m17-*-results",
    "docs/m17-06-rubric-v2",
    "docs/m17-repro-222-results",
    "docs/m18-00-design",
    "docs/m18-01-b0-audit",
    "docs/m18-02-so101-identity",
)
DIMENSION_LEDGERS = (
    "docs/m16-02-results/reference-sketch.json",
    "docs/m16-02-results/plate-height-measurement.json",
    "docs/m17-01-input-pack/blind-dimensions.json",
)
CAPTURE_README = "docs/m17-01-input-pack/README.md"
COMPARISON = "docs/m17-repro-222-results/comparison.json"
GATE_TOKENS = ("pass", "PASS", "FAIL", "✓", "✗", "fail")


def file_record(root, path):
    data = path.read_bytes()
    return {
        "path": path.relative_to(root).as_posix(),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def document_record(root, path):
    record = file_record(root, path)
    if path.suffix == ".md":
        for line in path.read_text(encoding="utf-8").split("\n"):
            if line.startswith("# "):
                record["title"] = line[2:]
                break
    return record


def table_rows(path):
    if path.is_file():
        with path.open(encoding="utf-8") as source:
            for number, line in enumerate(source, start=1):
                row = line.strip()
                if row.startswith("|"):
                    yield number, row


def capture_records(path):
    captures = []
    for _, row in table_rows(path):
        cells = [cell.strip() for cell in row[1:].removesuffix("|").split("|")]
        if len(cells) != 6 or len(cells[0]) != 1 or not "A" <= cells[0] <= "Z":
            continue
        capture, session_id, orientation, frames, rgb_format, package_sha256 = cells
        captures.append({
            "capture": capture,
            "session_id": session_id.strip("`"),
            "orientation": orientation,
            "frames": int(frames),
            "rgb_format": rgb_format,
            "package_sha256": package_sha256.strip("`"),
        })
    return captures


def build_index(root):
    root = Path(root)
    document_dirs = sorted({
        path for pattern in DOCUMENT_PATTERNS for path in root.glob(pattern)
        if path.is_dir()
    })
    documents = sorted(
        (path for directory in document_dirs for path in directory.rglob("*")
         if path.is_file()),
        key=lambda path: path.relative_to(root).as_posix(),
    )
    model_scripts = sorted(path for path in root.glob("scripts/m17_model/*.py")
                           if path.is_file())
    dimensions = {
        ledger: json.loads((root / ledger).read_text(encoding="utf-8"))
        for ledger in DIMENSION_LEDGERS if (root / ledger).is_file()
    }
    gate_records = []
    for directory in document_dirs:
        readme = directory / "README.md"
        for number, row in table_rows(readme):
            if any(token in row for token in GATE_TOKENS):
                gate_records.append({
                    "source_file": readme.relative_to(root).as_posix(),
                    "line": number,
                    "text": row,
                })

    structured_gate_records = {}
    comparison = root / COMPARISON
    if comparison.is_file():
        scorer = json.loads(comparison.read_text(encoding="utf-8"))["scorer"]
        structured_gate_records[COMPARISON] = {
            "gate_a": scorer["gate_a"], "gate_b": scorer["gate_b"],
        }

    return {
        "schema": "m17-asset-index/1",
        "documents": [document_record(root, path) for path in documents],
        "captures": capture_records(root / CAPTURE_README),
        "dimensions": dimensions,
        "model_scripts": [file_record(root, path) for path in model_scripts],
        "gate_records": gate_records,
        "structured_gate_records": structured_gate_records,
    }


def render_json(index):
    return json.dumps(index, sort_keys=True, ensure_ascii=False, indent=1) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    output = render_json(build_index(args.root))
    if args.out is None:
        print(output, end="")
    else:
        args.out.write_bytes(output.encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
