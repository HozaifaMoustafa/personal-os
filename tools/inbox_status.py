#!/usr/bin/env python3
"""Inbox status for personal-os. Works standalone, without Claude.

    python tools/inbox_status.py              # one-screen summary
    python tools/inbox_status.py --json       # machine-readable
    python tools/inbox_status.py --archive    # move "[done YYYY-MM-DD]" lines to archive/YYYY-MM.md

For each lane inbox (inboxes/<lane>/inbox.md) it reports open lines, the
oldest open item and its age, and stale items (older than stale_after_days
from personal-os.yaml, default 14). Lines that do not follow the inbox
format are reported as malformed instead of being ignored silently.
Nothing is ever deleted: --archive moves done lines, it never drops them.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
import _people  # noqa: E402

DEFAULT_STALE_DAYS = 14


def scan_inbox(path: Path, today: dt.date, stale_days: int) -> dict:
    open_items, done_items, malformed = [], [], []
    for n, raw in enumerate(_common.read_text(path).splitlines(), start=1):
        if not _common.looks_like_item(raw):
            continue
        item = _common.parse_inbox_line(raw)
        if item is None:
            malformed.append({"line": n, "text": raw})
        elif item.is_done:
            done_items.append(item)
        else:
            open_items.append(item)
    oldest = min(open_items, key=lambda i: i.date) if open_items else None
    stale = [i for i in open_items if (today - i.date).days > stale_days]
    return {
        "open": len(open_items),
        "done_waiting_archive": len(done_items),
        "oldest_date": oldest.date.isoformat() if oldest else None,
        "oldest_age_days": (today - oldest.date).days if oldest else None,
        "oldest_text": oldest.what if oldest else None,
        "stale": [{"date": i.date.isoformat(), "age_days": (today - i.date).days, "from": i.source,
                   "what": i.what} for i in sorted(stale, key=lambda i: i.date)],
        "malformed": malformed,
    }


def fomo_summary(root: Path, today: dt.date) -> dict:
    """Front-door numbers: undecided captures, commitments vs cap, radar counts."""
    import _fomo
    import radar as radar_mod
    import triage as triage_mod

    if not (root / _fomo.CAPTURE_INBOX).exists():
        return {}
    r = radar_mod.radar(root, today)
    s = triage_mod.status(root, today)
    return {"undecided": s["undecided"], "active_commitments": s["active_commitments"], "cap": s["cap"],
            "overdue": len(r["overdue"]), "due_7_days": len(r["next_7_days"]),
            "due_8_to_14_days": len(r["days_8_to_14"]), "revisit_due": len(r["revisit_due"])}


def lane_inboxes(root: Path) -> list[tuple[str, Path]]:
    base = root / "inboxes"
    if not base.is_dir():
        return []
    return [(p.parent.name, p) for p in sorted(base.glob("*/inbox.md")) if not p.parent.name.startswith("_")]


def status(root: Path, today: dt.date, stale_days: int | None = None) -> dict:
    cfg = _common.load_config(root)
    stale_days = stale_days or int(cfg.get("stale_after_days") or DEFAULT_STALE_DAYS)
    lanes = {lane: scan_inbox(path, today, stale_days) for lane, path in lane_inboxes(root)}
    people = [_people.touchpoint(p, today) for p in _people.people(root)]
    open_total = sum(l["open"] for l in lanes.values())
    ages = [l["oldest_age_days"] for l in lanes.values() if l["oldest_age_days"] is not None]
    return {
        "today": today.isoformat(),
        "fomo": fomo_summary(root, today),
        "stale_after_days": stale_days,
        "lanes": lanes,
        "people": people,
        "totals": {
            "overdue_touchpoints": sum(1 for p in people if p["overdue"]),
            "i_owe_them": sum(len(p["i_owe_them"]) for p in people),
            "open": open_total,
            "stale": sum(len(l["stale"]) for l in lanes.values()),
            "oldest_open_days": max(ages) if ages else 0,
            "done_waiting_archive": sum(l["done_waiting_archive"] for l in lanes.values()),
            "malformed": sum(len(l["malformed"]) for l in lanes.values()),
        },
    }


def archive_header(root: Path, lane: str, month: str) -> str:
    s = _common.load_strings(root)
    b = s.get("briefs", {}).get("archive", {})
    fill = lambda text: text.replace("{{ lane }}", lane).replace("{{ month }}", month)  # noqa: E731
    return (f"> **{s.get('brief_what', 'What it is')}:** {fill(b.get('what', 'Finished inbox lines.'))}\n"
            f"> **{s.get('brief_need', 'What I need from you')}:** {fill(b.get('need', 'Nothing.'))}\n"
            f"> **{s.get('brief_when', 'By when')}:** {fill(b.get('when', 'No deadline.'))}\n\n"
            f"# Archive: {lane} · {month}\n\n")


def archive(root: Path) -> list[str]:
    """Move done lines from each inbox to inboxes/<lane>/archive/YYYY-MM.md."""
    moved: list[str] = []
    for lane, path in lane_inboxes(root):
        keep: list[str] = []
        by_month: dict[str, list[str]] = {}
        text = _common.read_text(path)
        for raw in text.splitlines():
            item = _common.parse_inbox_line(raw) if _common.looks_like_item(raw) else None
            if item and item.is_done:
                by_month.setdefault(item.done.strftime("%Y-%m"), []).append(raw.rstrip())
            else:
                keep.append(raw)
        if not by_month:
            continue
        for month, lines in sorted(by_month.items()):
            target = path.parent / "archive" / f"{month}.md"
            header = "" if target.exists() else archive_header(root, lane, month)
            _common.append_text(target, header + "\n".join(lines) + "\n")
            moved += [f"{lane}: {l}" for l in lines]
        _common.write_text(path, "\n".join(keep) + ("\n" if text.endswith("\n") else ""))
    return moved


def format_report(data: dict) -> str:
    out = [f"Inbox status · {data['today']} · stale after {data['stale_after_days']} days", ""]
    if not data["lanes"]:
        return "\n".join(out + ["No inboxes found (expected inboxes/<lane>/inbox.md). Run setup.py first."])
    width = max(len(l) for l in data["lanes"]) + 2
    out.append(f"{'lane'.ljust(width)}open  oldest      age  stale")
    for lane, info in data["lanes"].items():
        oldest = info["oldest_date"] or "-"
        age = "-" if info["oldest_age_days"] is None else f"{info['oldest_age_days']}d"
        flag = f"{len(info['stale'])} STALE" if info["stale"] else "-"
        out.append(f"{lane.ljust(width)}{str(info['open']).rjust(4)}  {oldest.ljust(10)}  {age.rjust(4)}  {flag}")
    t = data["totals"]
    out += ["", f"Total open: {t['open']} · stale: {t['stale']} · oldest open: {t['oldest_open_days']} days"]
    stale = [(lane, s) for lane, info in data["lanes"].items() for s in info["stale"]]
    if stale:
        out += ["", "Stale (decide: do it, re-date with a reason, or mark done as dropped):"]
        out += [f"  [{lane}] {s['date']} ({s['age_days']}d, from {s['from']}) {s['what']}" for lane, s in stale]
    if t["done_waiting_archive"]:
        out += ["", f"{t['done_waiting_archive']} done line(s) waiting: run with --archive to move them."]
    people = data.get("people") or []
    if people:
        t2 = data["totals"]
        out += ["", f"People: {len(people)} · overdue touchpoints {t2['overdue_touchpoints']} · "
                    f"things you owe {t2['i_owe_them']} (details: python tools/people.py overdue)"]
        for p in people:
            if p["overdue"]:
                out.append(f"  {p['name']}: last contact {p['last_contact']}, "
                           f"{p['overdue_by_days']}d past the {p['cadence_days']}-day rhythm")
            for owe in p["i_owe_them"]:
                out.append(f"  {p['name']}: you owe them: {owe}")
    f = data.get("fomo") or {}
    if f:
        out += ["", f"Front door: {f['undecided']} undecided capture(s) (/triage) · commitments "
                    f"{f['active_commitments']}/{f['cap']} · overdue {f['overdue']} · due in 7 days {f['due_7_days']} "
                    f"· 8-14 days {f['due_8_to_14_days']} · parked due for revisit {f['revisit_due']} "
                    "(details: python tools/radar.py)"]
    bad = [(lane, m) for lane, info in data["lanes"].items() for m in info["malformed"]]
    if bad:
        out += ["", "Malformed lines (expected `- [YYYY-MM-DD . from <lane>] <what>`):"]
        out += [f"  inboxes/{lane}/inbox.md:{m['line']}: {m['text']}" for lane, m in bad]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent,
                    help="workspace folder (default: the folder above tools/)")
    ap.add_argument("--json", action="store_true", help="print JSON")
    ap.add_argument("--archive", action="store_true", help="move done lines to the monthly archive first")
    ap.add_argument("--stale-days", type=int, help="override stale_after_days")
    ap.add_argument("--today", help="YYYY-MM-DD (default: today)")
    args = ap.parse_args(argv)
    _common.safe_stdout()
    root = args.root.resolve()
    today = _common.today(args.today)
    moved = archive(root) if args.archive else []
    data = status(root, today, args.stale_days)
    if args.json:
        data["archived"] = moved
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        if args.archive:
            print(f"Archived {len(moved)} done line(s).\n")
        print(format_report(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
