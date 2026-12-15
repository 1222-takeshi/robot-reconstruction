#!/usr/bin/env python3
"""Reproducibility check for the maintained M17 model generation (stdlib only).

Two sub-commands:

  run      Build the maintained model scripts with headless Blender and write
           one compact JSON record: SHA-256 of every output file, the
           EXTRACTED_JSON dimensions, the existing scorer gate result
           (scripts/m17_scorer/score_run.py, unchanged), the sha256 of the
           input scripts and the tool versions. No absolute paths or host
           names are recorded.
  compare  Compare two such records and emit a JSON and/or markdown summary.

The comparison reports agreement only. It introduces no tolerance, pass line
or criterion: numbers are reported as equal / not equal with the absolute
difference, and the existing gate booleans are compared as they are.

The Blender wrapper defaults to the repository's documented home-relative
wrapper ~/rr185-run/run-blender.sh (override with --blender or RR_BLENDER). The
unchanged scorer always uses that same fixed wrapper, so with a different
--blender the build and scorer steps run on different Blender installs; a
warning is printed and --no-scorer avoids the mismatch.

Example:
  python3 scripts/reproducibility/m17_model_repro.py run --out run1.json
  python3 scripts/reproducibility/m17_model_repro.py run --out run2.json
  python3 scripts/reproducibility/m17_model_repro.py compare run1.json run2.json \
      --out-json cmp.json --out-md cmp.md
"""
import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL_DIR = os.path.join(REPO, "scripts", "m17_model")
SCORER_DIR = os.path.join(REPO, "scripts", "m17_scorer")
DEFAULT_BLENDER = os.path.join("~", "rr185-run", "run-blender.sh")
TARGETS = {
    "base": "build_robot_base.py",
    "top": "build_robot_top.py",
    "mount": "build_mount_example.py",
}
INPUT_SCRIPTS = [
    os.path.join("scripts", "m17_model", f) for f in TARGETS.values()
] + [os.path.join("scripts", "m17_scorer", f)
     for f in ("score_run.py", "score_logic.py", "gate_check.py")]
MAX_LISTED_DIFFS = 50


# ---------------------------------------------------------------- hashing
def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def hash_dir(directory):
    """{relative file name: {sha256, bytes}} for every file under directory."""
    out = {}
    for root, _dirs, files in os.walk(directory):
        for name in files:
            path = os.path.join(root, name)
            rel = os.path.relpath(path, directory).replace(os.sep, "/")
            out[rel] = {"sha256": sha256_file(path), "bytes": os.path.getsize(path)}
    return dict(sorted(out.items()))


# ----------------------------------------------------------- PNG decoding
def decode_png(data):
    """Decode an 8-bit non-interlaced PNG (gray, RGB, gray+alpha, RGBA).

    Returns (width, height, channels, bytes) or None when unsupported.
    """
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos, idat, header = 8, [], None
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if header is None or not idat:
        return None
    width, height, depth, ctype, _comp, _filt, interlace = header
    channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(ctype)
    if depth != 8 or interlace != 0 or channels is None:
        return None
    raw = zlib.decompress(b"".join(idat))
    stride = width * channels
    if len(raw) != height * (stride + 1):
        return None
    rows, prev = [], bytearray(stride)
    for y in range(height):
        base = y * (stride + 1)
        ftype, line = raw[base], bytearray(raw[base + 1:base + 1 + stride])
        for i in range(stride):
            a = line[i - channels] if i >= channels else 0
            b = prev[i]
            c = prev[i - channels] if i >= channels else 0
            if ftype == 1:
                line[i] = (line[i] + a) & 255
            elif ftype == 2:
                line[i] = (line[i] + b) & 255
            elif ftype == 3:
                line[i] = (line[i] + ((a + b) >> 1)) & 255
            elif ftype == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[i] = (line[i] + pred) & 255
            elif ftype != 0:
                return None
        rows.append(bytes(line))
        prev = line
    return width, height, channels, b"".join(rows)


def png_chunk_digests(data):
    """{chunk label: short sha256} for every PNG chunk. tEXt chunks are
    labelled by keyword; repeated labels get a numeric suffix. IDAT chunks
    are combined into one entry. None when the data is not a PNG."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    out, idat, pos = {}, [], 8
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        label = kind.decode("latin-1")
        if kind == b"IDAT":
            idat.append(body)
            continue
        if kind == b"tEXt":
            label += ":" + body.split(b"\x00", 1)[0].decode("latin-1")
        base, n = label, 1
        while label in out:
            n += 1
            label = f"{base}#{n}"
        out[label] = sha256_bytes(body)[:12]
    out["IDAT"] = sha256_bytes(b"".join(idat))[:12]
    return out


def png_pixel_digest(data):
    """SHA-256 of the decoded pixel buffer, or None when not decodable."""
    dec = decode_png(data)
    if dec is None:
        return None
    w, h, c, pix = dec
    return sha256_bytes(f"{w}x{h}x{c}:".encode() + pix)


# ------------------------------------------- order-insensitive geometry
def _canon_ring(ring):
    """Rotate a face's vertex tuple so the smallest vertex comes first."""
    ring = [tuple(v) for v in ring]
    k = ring.index(min(ring))
    return tuple(ring[k:] + ring[:k])


def stl_geometry_digest(data):
    """Digest of a binary STL's triangle set, ignoring triangle order and the
    starting vertex of each triangle. Vertex winding, the stored normal and
    the 2-byte attribute word of every triangle are kept; only the 80-byte
    header is ignored. None if the byte length does not match a binary STL."""
    if len(data) < 84:
        return None
    (count,) = struct.unpack("<I", data[80:84])
    if len(data) != 84 + 50 * count:
        return None
    tris = []
    for i in range(count):
        f = struct.unpack_from("<12f", data, 84 + 50 * i)
        (attr,) = struct.unpack_from("<H", data, 84 + 50 * i + 48)
        tris.append((_canon_ring([f[3:6], f[6:9], f[9:12]]), tuple(f[0:3]), attr))
    tris.sort()
    return sha256_bytes(repr(tris).encode())


def obj_geometry_digest(text):
    """Digest of an OBJ's per-object elements as vertex coordinates (text as
    written), ignoring vertex/element order and vertex numbering. Kept: the
    object name, the material (usemtl) of every face, the element kind
    (face / line / point) and vertices that no element references. Normals,
    UVs, smoothing groups and comments are not part of the digest."""
    verts, owner, used = [], [], set()
    objects, current, material = {}, None, None
    for line in text.splitlines():
        if line.startswith("v "):
            verts.append(tuple(line.split()[1:4]))
            owner.append(current)
        elif line.startswith("o "):
            current = line[2:].strip()
            objects.setdefault(current, [])
        elif line.startswith("usemtl "):
            material = line[7:].strip()
        elif line[:2] in ("f ", "l ", "p "):
            if current is None:
                current = ""
                objects.setdefault(current, [])
            idx = [int(tok.split("/")[0]) for tok in line.split()[1:]]
            idx = [i - 1 if i > 0 else len(verts) + i for i in idx]
            used.update(idx)
            ring = _canon_ring([verts[i] for i in idx]) if line[0] == "f" \
                else tuple(verts[i] for i in idx)
            objects[current].append((line[0], material, ring))
    for i, v in enumerate(verts):
        if i not in used:
            objects.setdefault(owner[i], []).append(("loose", None, v))
    if not objects:
        return None
    return sha256_bytes(repr(sorted((str(n), sorted(e, key=repr))
                                    for n, e in objects.items())).encode())


# ----------------------------------------------------------- tree compare
def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def diff_trees(a, b, path=""):
    """Recursively compare two JSON values.

    Returns (leaves, equal, max_abs_diff, diffs); a diff is
    {"path", "a", "b"} (+ "abs_diff" for numbers). Numbers are equal only
    when ==; there is no tolerance.
    """
    if isinstance(a, dict) and isinstance(b, dict):
        leaves = equal = 0
        worst, diffs = 0.0, []
        for k in sorted(set(a) | set(b)):
            sub = f"{path}.{k}" if path else str(k)
            if k not in a or k not in b:
                leaves += 1
                diffs.append({"path": sub, "a": a.get(k, "<missing>"),
                              "b": b.get(k, "<missing>")})
                continue
            l, e, w, d = diff_trees(a[k], b[k], sub)
            leaves, equal, worst = leaves + l, equal + e, max(worst, w)
            diffs += d
        return leaves, equal, worst, diffs
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        leaves = equal = 0
        worst, diffs = 0.0, []
        for i, (x, y) in enumerate(zip(a, b)):
            l, e, w, d = diff_trees(x, y, f"{path}[{i}]")
            leaves, equal, worst = leaves + l, equal + e, max(worst, w)
            diffs += d
        return leaves, equal, worst, diffs
    if _is_num(a) and _is_num(b):
        if a == b:
            return 1, 1, 0.0, []
        d = abs(a - b)
        return 1, 0, d, [{"path": path, "a": a, "b": b, "abs_diff": d}]
    if type(a) is type(b) and a == b:
        return 1, 1, 0.0, []
    return 1, 0, 0.0, [{"path": path, "a": a, "b": b}]


def tree_summary(a, b):
    leaves, equal, worst, diffs = diff_trees(a, b)
    return {
        "leaf_values": leaves,
        "equal": equal,
        "different": leaves - equal,
        "max_abs_diff": worst,
        "differences": diffs[:MAX_LISTED_DIFFS],
    }


def _file_kind(name):
    return os.path.splitext(name)[1].lower().lstrip(".") or "other"


def compare_files(fa, fb, pixel_digest_a=None, pixel_digest_b=None,
                  geometry_a=None, geometry_b=None, chunks_a=None, chunks_b=None):
    """Compare two {name: {sha256, bytes}} maps, grouped by file."""
    out = {}
    for name in sorted(set(fa) | set(fb)):
        if name not in fa or name not in fb:
            out[name] = {"status": "only_in_" + ("a" if name in fa else "b")}
            continue
        entry = {
            "status": "identical" if fa[name]["sha256"] == fb[name]["sha256"]
            else "different",
            "sha256_a": fa[name]["sha256"], "sha256_b": fb[name]["sha256"],
            "bytes_a": fa[name]["bytes"], "bytes_b": fb[name]["bytes"],
        }
        pa = (pixel_digest_a or {}).get(name)
        pb = (pixel_digest_b or {}).get(name)
        if pa is not None and pb is not None:
            entry["pixels_identical"] = pa == pb
        ca = (chunks_a or {}).get(name)
        cb = (chunks_b or {}).get(name)
        if ca is not None and cb is not None:
            entry["png_differing_chunks"] = sorted(
                k for k in set(ca) | set(cb) if ca.get(k) != cb.get(k))
        ga = (geometry_a or {}).get(name)
        gb = (geometry_b or {}).get(name)
        if ga is not None and gb is not None:
            entry["geometry_identical"] = ga == gb
        out[name] = entry
    return out


def compare_records(rec_a, rec_b):
    """Compare two run records; returns the comparison record."""
    result = {"schema": "m17_model_repro_compare/1", "targets": {}}
    result["inputs_identical"] = rec_a.get("inputs") == rec_b.get("inputs")
    result["environment_identical"] = rec_a.get("environment") == rec_b.get("environment")
    names = sorted(set(rec_a.get("targets", {})) | set(rec_b.get("targets", {})))
    for name in names:
        ta = rec_a.get("targets", {}).get(name)
        tb = rec_b.get("targets", {}).get(name)
        if ta is None or tb is None:
            result["targets"][name] = {"status": "only_in_" + ("a" if ta else "b")}
            continue
        files = compare_files(ta.get("files", {}), tb.get("files", {}),
                              ta.get("png_pixel_sha256"), tb.get("png_pixel_sha256"),
                              ta.get("geometry_sha256"), tb.get("geometry_sha256"),
                              ta.get("png_chunk_sha256"), tb.get("png_chunk_sha256"))
        result["targets"][name] = {
            "return_codes": [ta.get("returncode"), tb.get("returncode")],
            "files": files,
            "dimensions": tree_summary(ta.get("reports", {}), tb.get("reports", {})),
        }
    if "scorer" in rec_a or "scorer" in rec_b:
        sa, sb = rec_a.get("scorer"), rec_b.get("scorer")
        if sa is None or sb is None:
            result["scorer"] = {"status": "only_in_" + ("a" if sa else "b")}
        else:
            result["scorer"] = {
                "gate_present": [isinstance(sa.get("gate"), dict),
                                 isinstance(sb.get("gate"), dict)],
                "gate_a": sa.get("gate"), "gate_b": sb.get("gate"),
                "gate_identical": (isinstance(sa.get("gate"), dict)
                                   and sa.get("gate") == sb.get("gate")),
                "all_values": tree_summary(sa, sb),
            }
    result["summary"] = summarise(result)
    return result


def summarise(cmp):
    files = [(t, n, f) for t, v in cmp["targets"].items()
             for n, f in v.get("files", {}).items()]
    by_kind = {}
    for _t, n, f in files:
        k = by_kind.setdefault(_file_kind(n), {"identical": 0, "different": 0, "other": 0,
                                               "different_but_same_content": 0})
        if f["status"] == "different" and (f.get("pixels_identical")
                                           or f.get("geometry_identical")):
            k["different_but_same_content"] += 1
        k[f["status"] if f["status"] in ("identical", "different") else "other"] += 1
    dim_diff = sum(v["dimensions"]["different"] for v in cmp["targets"].values()
                   if "dimensions" in v)
    summary = {
        "files_total": len(files),
        "files_by_kind": dict(sorted(by_kind.items())),
        "dimension_values_different": dim_diff,
        "inputs_identical": cmp["inputs_identical"],
        "environment_identical": cmp["environment_identical"],
        # facts that would otherwise make an empty comparison look like agreement
        "targets_missing_in_one_run": sorted(
            t for t, v in cmp["targets"].items() if "status" in v),
        "files_missing_in_one_run": sorted(
            f"{t}/{n}" for t, n, f in files if f["status"].startswith("only_in_")),
        "targets_with_nonzero_return_code": sorted(
            t for t, v in cmp["targets"].items()
            if "return_codes" in v and v["return_codes"] != [0, 0]),
        "targets_without_dimension_values": sorted(
            t for t, v in cmp["targets"].items()
            if "dimensions" in v and v["dimensions"]["leaf_values"] == 0),
    }
    if "scorer" in cmp:
        summary["scorer_compared"] = "gate_identical" in cmp["scorer"]
    if "gate_identical" in cmp.get("scorer", {}):
        summary["scorer_gate_identical"] = cmp["scorer"]["gate_identical"]
        summary["scorer_values_different"] = cmp["scorer"]["all_values"]["different"]
    return summary


def render_markdown(cmp):
    """Compact markdown table of a comparison record."""
    s = cmp["summary"]
    lines = ["# Reproducibility comparison", "",
             f"- inputs identical: {s['inputs_identical']}",
             f"- environment identical: {s['environment_identical']}",
             f"- files compared: {s['files_total']}"]
    for key in ("targets_missing_in_one_run", "files_missing_in_one_run",
                "targets_with_nonzero_return_code", "targets_without_dimension_values"):
        if s[key]:
            lines.append(f"- {key.replace('_', ' ')}: {', '.join(s[key])}")
    if s.get("scorer_compared") is False:
        lines.append("- scorer: not compared (missing in one run or no gate output)")
    lines.append("")
    lines += ["| kind | byte-identical | byte-different | of which same decoded content | other |",
              "| --- | ---: | ---: | ---: | ---: |"]
    for kind, c in s["files_by_kind"].items():
        lines.append(f"| {kind} | {c['identical']} | {c['different']} | "
                     f"{c['different_but_same_content']} | {c['other']} |")
    lines += ["", "| target | file | status | sha256 (a) | pixels identical | geometry identical |",
              "| --- | --- | --- | --- | --- | --- |"]
    for t, v in cmp["targets"].items():
        for n, f in v.get("files", {}).items():
            digest = f.get("sha256_a", "")[:16]
            px = f.get("pixels_identical", "")
            geo = f.get("geometry_identical", "")
            lines.append(f"| {t} | {n} | {f['status']} | {digest} | {px} | {geo} |")
    chunks = sorted({c for v in cmp["targets"].values() for f in v.get("files", {}).values()
                     for c in f.get("png_differing_chunks", [])})
    if chunks:
        lines += ["", "- PNG chunks that differ between the runs: " + ", ".join(chunks)]
    lines += ["", "| target | dimension values | equal | different | max abs diff |",
              "| --- | ---: | ---: | ---: | ---: |"]
    for t, v in cmp["targets"].items():
        d = v.get("dimensions")
        if d:
            lines.append(f"| {t} | {d['leaf_values']} | {d['equal']} | "
                         f"{d['different']} | {d['max_abs_diff']} |")
    if "gate_identical" in cmp.get("scorer", {}):
        sc = cmp["scorer"]
        lines += ["", f"- scorer gate identical: {sc['gate_identical']}",
                  f"- scorer values compared: {sc['all_values']['leaf_values']}, "
                  f"different: {sc['all_values']['different']}, "
                  f"max abs diff: {sc['all_values']['max_abs_diff']}"]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------- run
def sanitise(text, *roots):
    """Remove absolute paths and the host name from free text."""
    for root in sorted({r for r in roots if r}, key=len, reverse=True):
        text = text.replace(root, "<path>")
    home = os.path.expanduser("~")
    text = text.replace(home, "~")
    return re.sub(r"(/[^\s'\"]+){2,}", "<path>", text)


def environment(blender):
    env = {
        "system": platform.system(),
        "machine": platform.machine(),
        "tool_python": platform.python_version(),
    }
    try:
        p = subprocess.run([blender, "--version"], capture_output=True, text=True,
                           timeout=120)
        env["blender_version"] = [ln.strip() for ln in p.stdout.splitlines()
                                  if ln.strip()][:4]
        q = subprocess.run(
            [blender, "--background", "--python-expr",
             "import sys;print('BLENDER_PY=' + sys.version.split()[0])"],
            capture_output=True, text=True, timeout=120)
        m = re.search(r"BLENDER_PY=(\S+)", q.stdout)
        env["blender_python"] = m.group(1) if m else None
    except (OSError, subprocess.SubprocessError) as exc:
        env["blender_version"] = f"unavailable: {type(exc).__name__}"
    return env


def parse_reports(stdout):
    """All single-line `<TAG>_JSON: <json>` reports a build script printed
    (EXTRACTED_JSON, EQUIPMENT_JSON, FIT_JSON, ...), keyed by tag."""
    out = {}
    for m in re.finditer(r"^([A-Z_]+_JSON):[ \t]*(.+)$", stdout, re.M):
        try:
            out[m.group(1)] = json.loads(m.group(2))
        except ValueError:
            out[m.group(1)] = "<unparsable:" + sha256_bytes(m.group(2).encode())[:12] + ">"
    return out


def build_target(blender, script, out_dir, timeout):
    cmd = [blender, "--background", "--python-exit-code", "1", "--python", script,
           "--", "--out-dir", out_dir]
    rec = {}
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        rec.update(returncode=None, error=sanitise(f"{type(exc).__name__}: {exc}", out_dir))
        return rec
    rec["returncode"] = p.returncode
    rec["reports"] = parse_reports(p.stdout)
    if p.returncode != 0 or not rec["reports"]:
        rec["log_tail"] = sanitise((p.stdout + p.stderr)[-600:], out_dir)
    rec["files"] = hash_dir(out_dir) if os.path.isdir(out_dir) else {}
    pix, chunks = {}, {}
    for name in rec["files"]:
        if name.lower().endswith(".png"):
            with open(os.path.join(out_dir, name), "rb") as f:
                raw = f.read()
            digest = png_pixel_digest(raw)
            if digest:
                pix[name] = digest
            if png_chunk_digests(raw):
                chunks[name] = png_chunk_digests(raw)
    if pix:
        rec["png_pixel_sha256"] = pix
    if chunks:
        rec["png_chunk_sha256"] = chunks
    geo = {}
    for name in rec["files"]:
        ext = name.lower().rsplit(".", 1)[-1]
        if ext in ("obj", "stl"):
            with open(os.path.join(out_dir, name), "rb") as f:
                raw = f.read()
            digest = (stl_geometry_digest(raw) if ext == "stl"
                      else obj_geometry_digest(raw.decode("utf-8", "replace")))
            if digest:
                geo[name] = digest
    if geo:
        rec["geometry_sha256"] = geo
    return rec


def run_scorer(blender, work, timeout):
    """Run the unchanged scorer (score_run.py) on a copy of the base script."""
    run_dir = os.path.join(work, "scorer_run")
    os.makedirs(run_dir)
    shutil.copy(os.path.join(MODEL_DIR, TARGETS["base"]),
                os.path.join(run_dir, "build_model.py"))
    out_json = os.path.join(work, "scorer.json")
    # score_run.py resolves its Blender wrapper from the home directory;
    # the scorer is therefore run unmodified and only with the default path.
    try:
        p = subprocess.run([sys.executable, os.path.join(SCORER_DIR, "score_run.py"),
                            run_dir, out_json],
                           capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"error": sanitise(f"{type(exc).__name__}: {exc}", work)}
    if not os.path.isfile(out_json):
        return {"error": "scorer produced no output",
                "returncode": p.returncode,
                "log_tail": sanitise((p.stdout + p.stderr)[-600:], work)}
    with open(out_json, encoding="utf-8") as f:
        res = json.load(f)
    res.pop("run_dir", None)
    for key in [k for k in res if k.endswith("_log_tail")]:
        res[key] = sanitise(res[key], work)
    return res


def make_record(blender, targets, with_scorer, timeout):
    blender = os.path.expanduser(blender)
    rec = {"schema": "m17_model_repro_run/1",
           "inputs": {p.replace(os.sep, "/"): sha256_file(os.path.join(REPO, p))
                      for p in INPUT_SCRIPTS},
           "environment": environment(blender), "targets": {}}
    work = tempfile.mkdtemp(prefix="m17-repro-")
    try:
        for name in targets:
            out_dir = os.path.join(work, name)
            rec["targets"][name] = build_target(
                blender, os.path.join(MODEL_DIR, TARGETS[name]), out_dir, timeout)
        if with_scorer:
            rec["scorer"] = run_scorer(blender, work, timeout)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return rec


def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
        f.write("\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="build and record one run")
    r.add_argument("--out", required=True)
    r.add_argument("--blender", default=os.environ.get("RR_BLENDER", DEFAULT_BLENDER))
    r.add_argument("--targets", default="base,top,mount")
    r.add_argument("--no-scorer", action="store_true")
    r.add_argument("--timeout", type=int, default=900)
    c = sub.add_parser("compare", help="compare two run records")
    c.add_argument("a")
    c.add_argument("b")
    c.add_argument("--out-json")
    c.add_argument("--out-md")
    args = ap.parse_args(argv)

    if args.cmd == "run":
        targets = [t for t in args.targets.split(",") if t]
        unknown = [t for t in targets if t not in TARGETS]
        if unknown:
            ap.error(f"unknown targets: {unknown}")
        if not args.no_scorer and (os.path.expanduser(args.blender)
                                   != os.path.expanduser(DEFAULT_BLENDER)):
            print("warning: score_run.py ignores --blender and uses its own default "
                  "wrapper; the recorded environment describes --blender only",
                  file=sys.stderr)
        write_json(args.out, make_record(args.blender, targets,
                                         not args.no_scorer, args.timeout))
        return 0
    with open(args.a, encoding="utf-8") as fa, open(args.b, encoding="utf-8") as fb:
        cmp = compare_records(json.load(fa), json.load(fb))
    if args.out_json:
        write_json(args.out_json, cmp)
    md = render_markdown(cmp)
    if args.out_md:
        with open(args.out_md, "w", encoding="utf-8") as f:
            f.write(md)
    else:
        sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
