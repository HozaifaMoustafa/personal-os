#!/usr/bin/env python3
"""Turn approved calendar blocks into an .ics file you import yourself (the Calendar fallback).

    python tools/ics_export.py blocks.yaml                 # writes plans/YYYY-MM-DD_calendar_blocks.ics
    python tools/ics_export.py blocks.yaml --out my.ics

blocks.yaml is a list of blocks:

    - title: Revise joins (study)
      start: 2026-12-14 09:00
      minutes: 45
      note: optional text

Times are written as local "floating" times (no time zone), so they appear at
the same clock time in whatever calendar imports them. Nothing is sent,
shared or invited; importing the file is your own action. No network calls.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
import _yaml  # noqa: E402


def _escape(text: str) -> str:
    return (str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def _fold(line: str) -> str:
    """RFC 5545 line folding at 75 octets."""
    data = line.encode("utf-8")
    if len(data) <= 75:
        return line
    parts, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > (75 if not parts else 74):
            parts.append(cur.decode("utf-8"))
            cur = b""
        cur += b
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def build_ics(blocks: list, stamp: dt.datetime) -> str:
    if not isinstance(blocks, list) or not blocks:
        raise ValueError("blocks must be a non-empty list")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//personal-os//calendar-plan//EN", "CALSCALE:GREGORIAN"]
    for n, b in enumerate(blocks):
        try:
            start = dt.datetime.strptime(str(b["start"]).strip(), "%Y-%m-%d %H:%M")
            minutes = int(b.get("minutes", 60))
            title = str(b["title"]).strip()
        except (KeyError, ValueError, TypeError):
            raise ValueError(f"blocks[{n}] needs title, start (YYYY-MM-DD HH:MM) and minutes") from None
        if not title or not 5 <= minutes <= 12 * 60:
            raise ValueError(f"blocks[{n}]: title required and minutes between 5 and 720")
        end = start + dt.timedelta(minutes=minutes)
        uid = hashlib.sha1(f"{title}|{start.isoformat()}".encode("utf-8")).hexdigest()[:16]
        lines += ["BEGIN:VEVENT", f"UID:{uid}@personal-os.local",
                  f"DTSTAMP:{stamp.strftime('%Y%m%dT%H%M%SZ')}",
                  f"DTSTART:{start.strftime('%Y%m%dT%H%M%S')}", f"DTEND:{end.strftime('%Y%m%dT%H%M%S')}",
                  f"SUMMARY:{_escape(title)}"]
        if b.get("note"):
            lines.append(f"DESCRIPTION:{_escape(b['note'])}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("blocks", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--today", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    _common.safe_stdout()
    try:
        text = args.blocks.read_text(encoding="utf-8")
        blocks = json.loads(text) if args.blocks.suffix.lower() == ".json" else _yaml.loads(text, str(args.blocks))
        ics = build_ics(blocks, dt.datetime(2000, 1, 1) if args.today else dt.datetime.now(dt.timezone.utc))
    except (OSError, ValueError) as exc:
        print(f"ics-export error: {exc}", file=sys.stderr)
        return 2
    out = args.out or (args.root.resolve() / "plans" / f"{_common.today(args.today).isoformat()}_calendar_blocks.ics")
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="") as fh:  # .ics requires CRLF line endings
        fh.write(ics)
    print(f"Wrote {len(blocks)} block(s) to {out}. Import it into your calendar yourself; nothing was sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
