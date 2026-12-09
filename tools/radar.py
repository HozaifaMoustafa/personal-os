#!/usr/bin/env python3
"""Expiry radar: what is due soon, what is overdue, and what is due for a second look.

    python tools/radar.py            # deadlines in the next 7 and 14 days, overdue, revisit due
    python tools/radar.py --sweep    # first move undecided items past their deadline to triage/missed.md
    python tools/radar.py --json

Looks at the capture inbox, parked items and lane inboxes (lines with [due ...]).
--sweep only moves items nobody decided on (captured or parked). Committed lane
items past their deadline stay in their lane and are listed as overdue, because
only you can decide what happens to a commitment. Works without Claude.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
import _fomo  # noqa: E402
import triage  # noqa: E402


def _entries(root: Path) -> list[dict]:
    out = []
    sources = [("captured", root / _fomo.CAPTURE_INBOX), ("parked", root / _fomo.STATE_FILES["parked"])]
    sources += [(f"lane:{p.parent.name}", p) for p in _fomo.lane_inbox_files(root)]
    for where, path in sources:
        for it in _fomo.read_items(path):
            if it.done:
                continue
            out.append({"where": where, "item": it})
    return out


def sweep(root: Path, today: dt.date) -> list[str]:
    """Move undecided items (captured or parked) whose deadline has passed to missed.md."""
    moved = []
    for kind in ("capture", "parked"):
        path = root / (_fomo.CAPTURE_INBOX if kind == "capture" else _fomo.STATE_FILES["parked"])
        for it in _fomo.read_items(path):
            if it.due and it.due < today:
                _fomo.remove_line(path, it.raw)
                for key in ("revisit", "parked"):
                    it.markers.pop(key, None)
                it.markers["missed"] = today.isoformat()
                _fomo.append_line(root / _fomo.STATE_FILES["missed"], it.line(), triage.header("missed"))
                _fomo.log_event(root, today, "miss", it.id or "000000", it.text, f"deadline {it.due.isoformat()}")
                moved.append(f"[{it.id}] {it.text} (deadline {it.due.isoformat()})")
    return moved


def radar(root: Path, today: dt.date) -> dict:
    def row(e):
        it = e["item"]
        return {"id": it.id, "where": e["where"], "text": it.text,
                "due": it.due.isoformat() if it.due else None,
                "days": (it.due - today).days if it.due else None,
                "revisit": it.revisit.isoformat() if it.revisit else None}

    entries = _entries(root)
    with_due = sorted((e for e in entries if e["item"].due), key=lambda e: (e["item"].due, e["item"].text))
    overdue = [row(e) for e in with_due if e["item"].due < today]
    next7 = [row(e) for e in with_due if 0 <= (e["item"].due - today).days <= 7]
    next14 = [row(e) for e in with_due if 7 < (e["item"].due - today).days <= 14]
    revisit = sorted((e for e in entries if e["where"] == "parked" and e["item"].revisit
                      and e["item"].revisit <= today), key=lambda e: (e["item"].revisit, e["item"].text))
    return {"today": today.isoformat(), "overdue": overdue, "next_7_days": next7, "days_8_to_14": next14,
            "revisit_due": [row(e) for e in revisit]}


def format_radar(data: dict, moved: list[str] | None = None) -> str:
    out = [f"Radar · {data['today']}"]
    if moved:
        out += ["", f"Moved to triage/missed.md (deadline passed before a decision; nothing to do): {len(moved)}"]
        out += [f"  {m}" for m in moved]

    def block(title, rows, show_days=True):
        out.extend(["", f"{title}: {len(rows)}"])
        for r in rows:
            when = f"{r['due']} ({r['days']:+d}d)" if show_days and r["due"] else f"revisit {r['revisit']}"
            out.append(f"  [{r['id'] or '-'}] {when} · {r['where']} · {r['text']}")

    block("Overdue (undecided ones move to missed.md with --sweep; commitments stay in their lane)", data["overdue"])
    block("Due in the next 7 days", data["next_7_days"])
    block("Due in 8-14 days", data["days_8_to_14"])
    block("Parked items due for a second look", data["revisit_due"], show_days=False)
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--sweep", action="store_true", help="move undecided items past their deadline to missed.md")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--today", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    _common.safe_stdout()
    root, today = args.root.resolve(), _common.today(args.today)
    moved = sweep(root, today) if args.sweep else []
    data = radar(root, today)
    if args.json:
        print(json.dumps({**data, "moved_to_missed": moved}, indent=2, ensure_ascii=False))
    else:
        print(format_radar(data, moved))
    return 0


if __name__ == "__main__":
    sys.exit(main())
