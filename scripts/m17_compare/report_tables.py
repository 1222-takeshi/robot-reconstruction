#!/usr/bin/env python3
"""Generate the result-record tables of an M17 comparison cycle."""

import argparse
import hashlib
import json
from pathlib import Path

OVERALL_HEADER = (
    "| Frame | IoU | IoU (judged only) | Photo px | Render px "
    "| Render px with no valid depth |\n"
    "| ---: | ---: | ---: | ---: | ---: | ---: |"
)
PART_HEADER = (
    "| Frame | Part | `visible_render_px` | `coverage` | `render_only_px` "
    "| `render_only_share` |\n"
    "| ---: | --- | ---: | ---: | ---: | ---: |"
)


def load_comparison(path):
    data = Path(path).read_bytes()
    return json.loads(data.decode("utf-8")), hashlib.sha256(data).hexdigest()


def format_fixed(value):
    return "-" if value is None else f"{value:.4f}"


def format_share(value):
    if value is None:
        return "-"
    return "0.0" if value == 0 else f"{value:.4f}"


def overall_rows(view):
    return [
        str(view["frame_index"]),
        format_fixed(view.get("iou")),
        format_fixed(view.get("iou_judged")),
        str(view["photo_px"]),
        str(view["render_px"]),
        str(view["render_unknown_depth_px"]),
    ]


def part_rows(view):
    return [
        [
            str(view["frame_index"]),
            name,
            str(part["visible_render_px"]),
            format_fixed(part["coverage"]),
            str(part["render_only_px"]),
            format_share(part["render_only_share"]),
        ]
        for name, part in view["parts"].items()
    ]


def row_text(cells):
    return "| " + " | ".join(cells) + " |"


def render_markdown(comparison, source_name, sha256, selection=None):
    views = comparison["views"]
    lines = [
        "## Comparison tables (generated)",
        "",
        f"- Model variant: {comparison['model_variant']}",
        f"- Source: {Path(source_name).name}",
        f"- SHA-256: {sha256}",
        f"- Views: {len(views)}",
        "",
    ]
    if selection is not None:
        sectors = {item["frame_index"]: item["sector"] for item in selection}
        lines += ["| Frame | Sector |", "| ---: | --- |"]
        lines += [
            row_text([str(v["frame_index"]),
                      str(sectors.get(v["frame_index"], "-"))])
            for v in views
        ]
        lines.append("")
    lines.append(OVERALL_HEADER)
    lines += [row_text(overall_rows(v)) for v in views]
    lines += ["", PART_HEADER]
    lines += [row_text(r) for v in views for r in part_rows(v)]
    return "\n".join(lines) + "\n"


def same_file(a, b):
    a, b = Path(a), Path(b)
    if a.resolve() == b.resolve():
        return True
    return a.exists() and b.exists() and a.samefile(b)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("comparison", type=Path)
    parser.add_argument("--selection", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if args.out:
        for name, src in (("comparison", args.comparison),
                          ("--selection", args.selection)):
            if src and same_file(args.out, src):
                parser.error(f"--out must not overwrite the {name} input: "
                             f"{args.out}")
    comparison, sha256 = load_comparison(args.comparison)
    if args.selection:
        selection = json.loads(args.selection.read_text(encoding="utf-8"))
        selection = selection["selected"]
    else:
        selection = comparison.get("selected")
    text = render_markdown(comparison, args.comparison.name, sha256, selection)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
