#!/usr/bin/env python3
"""Script-led fit-check session (Issue #220), stdlib only.

Usage:
    python3 scripts/m17_fitcheck/fitcheck.py [--file SESSION.json]
    python3 scripts/m17_fitcheck/fitcheck.py --check          # report only
    python3 scripts/m17_fitcheck/fitcheck.py --retry-skipped  # re-ask skipped items
    python3 scripts/m17_fitcheck/fitcheck.py --redo STEP_ID   # re-ask one step
    python3 scripts/m17_fitcheck/fitcheck.py --checklist CHECKLIST.json  # also show checklist link summary

Answers are saved after every step, so an interrupted session resumes where it
stopped. The tool only records what the user enters: model values are shown as
reference and are never written as measurements, and estimates stay "estimated".
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
import unicodedata
from datetime import datetime, timezone

from fitcheck_steps import FRONT_X_MM, STEPS

SCHEMA = "m17-fitcheck-session/1"
DEFAULT_FILE = "m17_fitcheck_session.json"
MAX_MM = 1000.0  # typo guard (the plate is about 206 mm long)
NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)")
YES = {"y", "yes", "はい", "1"}
NO = {"n", "no", "いいえ", "0"}
NA = {"-", "na", "n/a", "該当なし"}
STATUSES = {"measured", "observed", "estimated", "skipped"}
SKIP = {"s", "skip", "スキップ"}
QUIT = {"q", "quit", "中断"}

INTRO = f"""\
M17 フィットチェック セッション (単位 mm)
- 基準座標: 原点=車軸中心線の中点 / +X=前(キャスター側) / +Y=ロボットの左 / +Z=上
- プレート中心線: 前後方向で左右の縁の中央を通り、車軸線の中点を横切る線
- X位置はプレート前縁からの距離を入力 (モデルX = {FRONT_X_MM} - 距離。換算はツールが行います)
- Y位置は中心線からのずれと左右を入力 (左=+Y, 右=-Y)
- 表示される「モデル値」は参考です。実測値としては記録されません
- 操作: 数値/y・n を入力 | s=スキップ(理由が必要) | q=中断(保存済み。再実行で続きから)"""


class Quit(Exception):
    pass


class Skip(Exception):
    pass


def parse_number(text, positive, signed=False):
    """Return (value, error). Rejects non-numeric, non-finite, huge; negative unless signed."""
    if not NUMBER.fullmatch(text):
        return None, "数値で入力してください (例: 12.5)"
    v = float(text)
    if not math.isfinite(v):
        return None, "有限の数値で入力してください"
    if v < 0 and not signed:
        return None, "負の値は入力できません"
    if positive and v == 0:
        return None, "0より大きい値を入力してください"
    if abs(v) > MAX_MM:
        return None, f"{MAX_MM:g} mm を超える値は入力できません (単位を確認してください)"
    return v, None


def parse_choice(text, choices):
    for i, (key, label) in enumerate(choices, 1):
        if text in (str(i), key, label):
            return key, None
    return None, "番号か名前で選んでください"


class Session:
    def __init__(self, path):
        self.path = path
        self.records = {}
        self.created = now()
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            bad = (
                not isinstance(data, dict)
                or data.get("schema") != SCHEMA
                or not isinstance(data.get("records"), dict)
                or not all(
                    isinstance(r, dict) and r.get("status") in STATUSES
                    and (r["status"] != "skipped" or isinstance(r.get("reason"), str))
                    for r in data["records"].values()
                )
            )
            if bad:
                raise ValueError(f"{path}: セッションファイルの形式が不正です (上書きしません)")
            self.records = data["records"]
            self.created = data.get("created", self.created)

    def save(self):
        data = {"schema": SCHEMA, "created": self.created, "updated": now(), "records": self.records}
        d = os.path.dirname(os.path.abspath(self.path))
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".fitcheck-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def missing(self):
        """Rows (step, state, detail) for steps that are not fully measured/observed."""
        rows = []
        for s in STEPS:
            rec = self.records.get(s.id)
            if rec is None:
                rows.append((s, "未入力", ""))
            elif rec["status"] == "skipped":
                rows.append((s, "スキップ", rec["reason"]))
            elif rec["status"] == "estimated":
                rows.append((s, "推定のまま", rec.get("note") or ""))
        return rows


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read(prompt, input_fn):
    """One line of input; normalises full-width characters; handles q / s."""
    text = unicodedata.normalize("NFKC", input_fn(prompt + " > ")).strip()
    low = text.lower()
    if low in QUIT:
        raise Quit
    if low in SKIP:
        raise Skip
    return text


def ask_field(field, answers, session, input_fn, out):
    prompt = field.prompt
    if field.kind == "choice":
        prompt += " [" + " / ".join(f"{i}={lbl}" for i, (_, lbl) in enumerate(field.choices, 1)) + "]"
    while True:
        text = read(prompt, input_fn)
        low = text.lower()
        if field.kind in ("pos", "nonneg", "signed"):
            value, err = parse_number(text, field.kind == "pos", field.kind == "signed")
        elif field.kind in ("yn", "ynna"):
            value, err = (True if low in YES else False if low in NO else None), None
            if value is None and not (field.kind == "ynna" and low in NA):
                err = "y か n で答えてください" + (" (該当なしは - )" if field.kind == "ynna" else "")
        elif field.kind == "choice":
            value, err = parse_choice(low, field.choices)
        else:  # text / otext
            value, err = text, (None if text or field.kind == "otext" else "空欄にはできません (測れない場合は s)")
        if err is None and field.check is not None:
            err = field.check(value, answers, session.records)
        if err is None:
            return value
        out(f"  ! {err}")


def ask_step(step, session, input_fn, out):
    out(f"\n■ {step.title}" + (f" (項目 #{step.item})" if step.item else "") + f"  [{step.tool}]")
    out(f"  {step.how}")
    for key, ref in step.params:
        if ref != "-":
            out(f"  - {key}: モデル値 {ref} (参考)")
    answers = {}
    try:
        for field in step.fields:
            if field.when is None or field.when(answers):
                answers[field.key] = ask_field(field, answers, session, input_fn, out)
    except Skip:
        reason = ""
        while not reason:
            reason = unicodedata.normalize("NFKC", input_fn("スキップ理由 > ")).strip()
        session.records[step.id] = {
            "part": step.part, "item": step.item, "status": "skipped", "reason": reason,
            "answers": {}, "derived": {}, "recorded_at": now(),
        }
        session.save()
        out("  → スキップとして記録しました (最後に未入力として一覧されます)")
        return
    derived, status, note = step.compute(answers, session.records)
    session.records[step.id] = {
        "part": step.part, "item": step.item, "status": status or step.evidence,
        "answers": answers, "derived": derived, "note": note,
        "model_reference": {k: v for k, v in step.params if v != "-"}, "recorded_at": now(),
    }
    session.save()
    for key, value in derived.items():
        out(f"  → {key} = {value}")
    if note:
        out(f"  注意: {note}")


def report(session, out):
    """Print the missing-data check. Returns True when nothing is missing."""
    rows = session.missing()
    done = len(STEPS) - len(rows)
    out(f"\n=== 不足データチェック: 完了 {done}/{len(STEPS)} ===")
    for step, state, detail in rows:
        out(f"  [{state}] {step.id}: {step.title}" + (f" — {detail}" if detail else ""))
    notes = [(s, session.records[s.id]["note"]) for s in STEPS
             if s.id in session.records and session.records[s.id].get("note")]
    for step, note in notes:
        out(f"  [注意] {step.id}: {note}")
    if rows:
        out("再実行で未入力から続けられます。スキップ項目は --retry-skipped、個別のやり直しは --redo STEP_ID。")
    else:
        out("すべての項目が記録されました。")
    return not rows


def checklist_summary(path, out):
    """Print a checklist link summary, separate from the missing-data check.

    Unlinked checklist entries are informational only: they are never counted
    as missing data and never affect exit codes. Returns the link report.
    """
    import checklist_link

    report = checklist_link.build_link_report(checklist_link.load_checklist(path))
    out("\n=== Checklist link (separate from missing-data check) ===")
    out(f"checklist: total {report['total']}, linked {report['linked_count']}, "
        f"unlinked {report['unlinked_count']}")
    if report["unlinked"]:
        out("unlinked: " + ", ".join(e["name"] for e in report["unlinked"]))
    return report


def run(path, input_fn=input, out=print, retry_skipped=False, redo=None, checklist=None):
    session = Session(path)
    folder = os.path.dirname(os.path.abspath(path))
    if not (os.path.isdir(folder) and os.access(folder, os.W_OK)):
        raise OSError(f"{path}: 保存先のフォルダに書き込めません")
    if redo:
        if redo not in {s.id for s in STEPS}:
            out(f"未知のステップID: {redo}")
            return 2
        session.records.pop(redo, None)
    todo = [s for s in STEPS if s.id not in session.records
            or (retry_skipped and session.records[s.id]["status"] == "skipped")]
    out(INTRO)
    if checklist:
        checklist_summary(checklist, out)
    if len(todo) < len(STEPS):
        out(f"\n既存の記録を読み込みました (残り {len(todo)}/{len(STEPS)} ステップ)。")
    part = None
    try:
        for step in todo:
            if step.part != part:
                part = step.part
                out(f"\n===== Part {part} =====")
            ask_step(step, session, input_fn, out)
    except (Quit, EOFError, KeyboardInterrupt):
        out("\n中断しました。ここまでの入力は保存済みです。再実行すると続きから始まります。")
        return 130
    report(session, out)
    return 0


def main(argv=None, input_fn=input, out=print):
    ap = argparse.ArgumentParser(description="M17 fit-check session tool")
    ap.add_argument("--file", default=DEFAULT_FILE, help="session JSON (default: %(default)s)")
    ap.add_argument("--check", action="store_true", help="report missing data only; exit 1 if any")
    ap.add_argument("--retry-skipped", action="store_true", help="ask skipped steps again")
    ap.add_argument("--redo", metavar="STEP_ID", help="discard and re-ask one step")
    ap.add_argument("--checklist", metavar="PATH",
                    help="m17-checklist/1 JSON; show which entries link to fit-check steps (informational)")
    args = ap.parse_args(argv)
    try:
        if args.check:
            complete = report(Session(args.file), out)
            if args.checklist:
                checklist_summary(args.checklist, out)
            return 0 if complete else 1
        return run(args.file, input_fn, out, args.retry_skipped, args.redo, checklist=args.checklist)
    except (ValueError, OSError) as exc:  # includes JSON decode errors
        out(f"エラー: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
