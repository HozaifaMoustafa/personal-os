#!/usr/bin/env python3
"""Scheduled reminders: print what is due today. Read-only; writes nothing.

    python tools/reminders.py                 # run every task, print what is due
    python tools/reminders.py --task deadline-digest
    python tools/reminders.py --tasks         # list each scheduled task and exactly what it does

The tasks and their settings come from connectors/scheduled-reminders.yaml.
Schedule this command yourself (cron, Task Scheduler, a Claude Desktop
scheduled task); see that file's setup steps. Works without Claude.
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
import _fomo  # noqa: E402
import _yaml  # noqa: E402
import radar  # noqa: E402

DONE_STATUSES = {"submitted", "graded", "done", "withdrawn", "rejected", "offer"}


def read_table(path: Path) -> list[dict]:
    """Rows of the first Markdown table in a lane file, as {header: value} (lowercased headers)."""
    if not path.exists():
        return []
    rows, header = [], None
    for line in _common.read_text(path).splitlines():
        if not line.startswith("|"):
            if header:
                break
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            header = [re.sub(r"\s*\(.*\)$", "", c).lower() for c in cells]
        elif set("".join(cells)) <= set("-: "):
            continue
        else:
            rows.append(dict(zip(header, cells)))
    return rows


def _date(value: str) -> dt.date | None:
    try:
        return _common.parse_date(value.strip()) if value.strip() else None
    except ValueError:
        return None


def config(root: Path) -> dict:
    path = root / "connectors" / "scheduled-reminders.yaml"
    return _yaml.load_file(path) if path.exists() else {"settings": {}, "scheduled_tasks": []}


def weekly_review(root: Path, today: dt.date, settings: dict) -> list[str]:
    cfg = _common.load_config(root)
    if today.strftime("%A").lower() != str(cfg.get("review_day", "friday")).lower():
        return []
    import triage
    s = triage.status(root, today)
    due7 = len(radar.radar(root, today)["next_7_days"])
    return [f"Weekly review today: {s['undecided']} undecided capture(s), {s['active_commitments']}/{s['cap']} "
            f"active commitments, {due7} item(s) due in 7 days. Open Claude Code and say /weekly."]


def deadline_digest(root: Path, today: dt.date, settings: dict) -> list[str]:
    days = int(settings.get("deadline_digest_days", 3))
    out = []
    for row in read_table(root / "lanes" / "courses" / "assignments.md"):
        due = _date(row.get("due", ""))
        if due and 0 <= (due - today).days <= days and row.get("status", "").lower() not in DONE_STATUSES:
            out.append(f"Assignment due {due.isoformat()} ({(due - today).days}d): "
                       f"{row.get('course', '')} · {row.get('assignment', '')} (status: {row.get('status', '-')})")
    data = radar.radar(root, today)
    for r in data["next_7_days"]:
        if r["days"] is not None and r["days"] <= days:
            out.append(f"Due {r['due']} ({r['days']}d) · {r['where']} · {r['text']}")
    return out


def application_follow_up(root: Path, today: dt.date, settings: dict) -> list[str]:
    after = int(settings.get("follow_up_after_days", 7))
    out = []
    for rel, date_col in (("lanes/jobs/applications.md", "applied on"), ("lanes/opportunities/internships.md", "date")):
        for row in read_table(root / rel):
            applied = _date(row.get(date_col, ""))
            if applied and row.get("status", "").lower() == "applied" and (today - applied).days >= after:
                out.append(f"Follow up: {row.get('company', '')} · {row.get('role', '')} "
                           f"(applied {applied.isoformat()}, {(today - applied).days} days ago) [{rel}]")
    return out


TASKS = {"weekly-review": weekly_review, "deadline-digest": deadline_digest,
         "application-follow-up": application_follow_up}


def run(root: Path, today: dt.date, only: str | None = None) -> dict[str, list[str]]:
    cfg = config(root)
    settings = cfg.get("settings") or {}
    out = {}
    for task in cfg.get("scheduled_tasks") or []:
        if only and task["id"] != only:
            continue
        fn = TASKS.get(task["id"])
        if fn:
            out[task["id"]] = fn(root, today, settings)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--task", choices=sorted(TASKS))
    ap.add_argument("--tasks", action="store_true", help="list scheduled tasks and exactly what each does")
    ap.add_argument("--today", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    _common.safe_stdout()
    root, today = args.root.resolve(), _common.today(args.today)
    if args.tasks:
        for task in config(root).get("scheduled_tasks") or []:
            print(f"{task['id']}\n  when:   {task['when']}\n  does:   {task['does']}\n  writes: {task['writes']}")
        return 0
    results = run(root, today, args.task)
    total = sum(len(v) for v in results.values())
    print(f"Reminders · {today.isoformat()} · {total} due" + ("" if total else " (nothing to do)"))
    for task, lines in results.items():
        for line in lines:
            print(f"  [{task}] {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
