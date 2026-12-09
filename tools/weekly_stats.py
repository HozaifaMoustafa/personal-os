#!/usr/bin/env python3
"""Weekly loop trend from Weekly_Log.md. Works standalone, without Claude.

    python tools/weekly_stats.py            # trend for the last 6 reviewed weeks
    python tools/weekly_stats.py --json

Reads the "### Metrics" table under each "## Week <start>" heading. Weeks with
empty metrics (not reviewed yet) are listed as "not reviewed".
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402

WEEK_RE = re.compile(r"^## Week (\S+)", re.M)
ROW_RE = re.compile(r"^\|\s*([a-z_]+)\s*\|\s*([^|]*?)\s*\|\s*$", re.M)
METRICS = ("planned", "done", "carried_over", "oldest_open_days", "overdue_touchpoints",
           "captured", "committed", "commitments_done", "parked", "dropped", "missed")


def parse_weeks(text: str) -> list[dict]:
    weeks = []
    heads = list(WEEK_RE.finditer(text))
    for n, m in enumerate(heads):
        body = text[m.end(): heads[n + 1].start() if n + 1 < len(heads) else len(text)]
        values: dict = {}
        for key, val in ROW_RE.findall(body):
            if key in METRICS:
                values[key] = int(val) if val.lstrip("-").isdigit() else None
        reviewed = values.get("planned") is not None and values.get("done") is not None
        weeks.append({"week": m.group(1), "reviewed": reviewed, **{k: values.get(k) for k in METRICS}})
    return weeks


def bar(done: int, planned: int, width: int = 10) -> str:
    if planned <= 0:
        return "·" * width
    filled = round(width * min(done, planned) / planned)
    return "█" * filled + "·" * (width - filled)


def format_trend(weeks: list[dict], last: int = 6) -> str:
    shown = weeks[-last:]
    if not shown:
        return "No weeks in Weekly_Log.md yet."
    out = ["Weekly loop trend (done / planned)", ""]
    for w in shown:
        if not w["reviewed"]:
            out.append(f"{w['week']}  not reviewed yet")
            continue
        out.append(f"{w['week']}  {bar(w['done'], w['planned'])}  {w['done']}/{w['planned']}"
                   f"  carried {w['carried_over'] or 0}  oldest open {w['oldest_open_days'] or 0}d"
                   f"  overdue people {w['overdue_touchpoints'] or 0}"
                   + (f"  | captured {w['captured']}: committed {w['committed'] or 0}, parked {w['parked'] or 0},"
                      f" dropped {w['dropped'] or 0}, missed {w['missed'] or 0}" if w.get("captured") is not None else ""))
    reviewed = [w for w in shown if w["reviewed"]]
    if len(reviewed) >= 2:
        rate = lambda w: w["done"] / w["planned"] if w["planned"] else 0  # noqa: E731
        first, latest = rate(reviewed[0]), rate(reviewed[-1])
        direction = "up" if latest > first else "down" if latest < first else "flat"
        out += ["", f"Completion {direction}: {first:.0%} → {latest:.0%} over {len(reviewed)} reviewed weeks."]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--weeks", type=int, default=6)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    _common.safe_stdout()
    log = args.root.resolve() / "Weekly_Log.md"
    if not log.exists():
        print("Weekly_Log.md not found. Run setup.py first.", file=sys.stderr)
        return 1
    weeks = parse_weeks(_common.read_text(log))
    if args.json:
        print(json.dumps(weeks[-args.weeks:], indent=2))
    else:
        print(format_trend(weeks, args.weeks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
