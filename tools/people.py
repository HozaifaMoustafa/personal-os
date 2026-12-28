#!/usr/bin/env python3
"""The People layer: per-person profile, inbox and log. Works without Claude.

    python tools/people.py list                                  # everyone, last contact, overdue
    python tools/people.py add "Sam Example" --type mentor [--cadence 30] [--channel email]
    python tools/people.py line sam-example --tag i-owe-them "Send the draft chapter"
    python tools/people.py log sam-example "Talked about internship options" [--date 2026-12-12]
    python tools/people.py done sam-example 2                    # mark open line 2 done
    python tools/people.py overdue                               # touchpoints past their cadence
    python tools/people.py context sam-example                   # what /prep and /followup read
    python tools/people.py promote "Jordan Lee" --type recruiter-or-hiring-manager

`context` reads ONLY this person's files (people/<slug>/), their relationship type
(people_types/<type>.yaml) and lane inbox lines that mention them. It never opens
another person's folder. `promote` turns a row in lanes/networking/contacts.md into a
person and marks the row "promoted" (the row is kept).

people/ is private: gitignored and blocked by the pre-commit check. Write only what you
choose; never store sensitive details about anyone. Nothing here sends anything.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
import _fomo  # noqa: E402
import _people  # noqa: E402
import _yaml  # noqa: E402


def add(root: Path, name: str, type_id: str, cadence: int | None, channel: str | None,
        today: dt.date) -> _people.Person:
    files = _people.render_files(root, name, type_id, cadence, channel, today, _common.load_strings(root))
    folder = root / Path(next(iter(files))).parent
    if folder.exists():
        raise _people.PeopleError(f"{folder.relative_to(root).as_posix()}/ already exists; nothing was changed")
    for rel, text in files.items():
        _common.write_text(root / rel, text)
    return _people.load_person(folder)


def add_line(root: Path, ref: str, tag: str, text: str, source: str, today: dt.date) -> str:
    if tag not in _people.TAGS:
        raise _people.PeopleError(f"tag must be one of {', '.join(_people.TAGS)}")
    clean = " ".join(text.split()).replace("[", "(").replace("]", ")")
    if not clean:
        raise _people.PeopleError("the line text is empty")
    person = _people.find(root, ref)
    line = _common.inbox_line(today, source, clean, tag)
    _fomo.append_line(person.folder / "inbox.md", line)
    return line


def add_log(root: Path, ref: str, summary: str, day: dt.date) -> str:
    clean = " ".join(summary.split())
    if not clean:
        raise _people.PeopleError("the summary is empty")
    person = _people.find(root, ref)
    line = f"- {day.isoformat()} · {clean}"
    _fomo.append_line(person.folder / "log.md", line)
    return line


def mark_done(root: Path, ref: str, number: int, today: dt.date) -> str:
    person = _people.find(root, ref)
    open_lines = [l for l in _people.inbox_lines(person) if not l.is_done]
    if not 1 <= number <= len(open_lines):
        raise _people.PeopleError(f"{person.slug} has open lines 1-{len(open_lines)}, not {number}")
    target = open_lines[number - 1]
    path = person.folder / "inbox.md"
    text = _common.read_text(path)
    _common.write_text(path, text.replace(target.raw, f"{target.raw} [done {today.isoformat()}]", 1))
    return target.what


def mentions(text: str, person: _people.Person) -> bool:
    low = text.lower()
    return person.name.lower() in low or f"[for {person.slug}]" in low or f"@{person.slug}" in low


def context(root: Path, ref: str, today: dt.date) -> dict:
    """Everything /prep and /followup may use for ONE person, and nothing else."""
    person = _people.find(root, ref)
    types = root / "people_types" / f"{person.type}.yaml"
    ptype = _yaml.load_file(types) if types.exists() else {}
    open_lines = [l for l in _people.inbox_lines(person) if not l.is_done]
    by_tag: dict[str, list[str]] = {t: [] for t in _people.TAGS}
    by_tag["untagged"] = []
    for n, l in enumerate(open_lines, start=1):
        what = l.what.replace(f"[{l.tag}]", "").strip() if l.tag else l.what
        by_tag[l.tag or "untagged"].append(f"{n}. {what} (since {l.date.isoformat()}, from {l.source})")
    related = []
    for f in _fomo.lane_inbox_files(root):
        for it in _fomo.read_items(f):
            if not it.done and mentions(it.raw, person):
                related.append(f"[{f.parent.name}] {it.text}" + (f" (due {it.markers['due']})" if it.markers.get("due") else ""))
    for it in _fomo.read_items(root / _fomo.CAPTURE_INBOX):
        if mentions(it.raw, person):
            related.append(f"[capture, undecided] {it.text}")
    profile_text = _common.read_text(person.folder / "profile.md")
    notes = profile_text.split("## Notes", 1)[1] if "## Notes" in profile_text else ""
    notes_lines = [l[2:].strip() for l in notes.splitlines() if l.startswith("- ") and l[2:].strip()]
    return {
        "person": {"slug": person.slug, "name": person.name, "type": person.type, "channel": person.channel,
                   "cadence_days": person.cadence_days},
        "touchpoint": _people.touchpoint(person, today),
        "open_lines": {k: v for k, v in by_tag.items() if v},
        "recent_log": [f"{d.isoformat()} · {s}" for d, s in _people.log_entries(person)[-5:]],
        "notes": notes_lines,
        "related_lane_items": related,
        "prep_checklist": ptype.get("prep_checklist", []),
        "followup_rules": ptype.get("followup_rules", {}),
        "files_read": sorted({f"people/{person.slug}/profile.md", f"people/{person.slug}/inbox.md",
                              f"people/{person.slug}/log.md", f"people_types/{person.type}.yaml"}),
    }


def promote(root: Path, name: str, type_id: str, cadence: int | None, today: dt.date) -> _people.Person:
    """Networking contact -> person. The contacts row is kept and marked as promoted."""
    path = root / "lanes" / "networking" / "contacts.md"
    if not path.exists():
        raise _people.PeopleError("no lanes/networking/contacts.md here; use `people.py add` instead")
    text = _common.read_text(path)
    rows = [l for l in text.splitlines() if l.startswith("|")]
    header = [_common.column_key(c) for c in rows[0].strip().strip("|").split("|")] if rows else []
    match = None
    for row in rows[2:]:
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if cells and cells[0].lower() == name.strip().lower():
            match = (row, cells)
            break
    if not match:
        raise _people.PeopleError(f"'{name}' is not a row in lanes/networking/contacts.md (first column must match)")
    row, cells = match
    channel = cells[header.index("channel")] if "channel" in header and cells[header.index("channel")] else None
    person = add(root, cells[0], type_id, cadence, channel, today)
    keep = [f"{h.capitalize()}: {cells[i]}" for i, h in enumerate(header)
            if 0 < i < len(cells) and cells[i] and h in ("where we met / how i know of them", "why contact")]
    if keep:
        prof = person.folder / "profile.md"
        ptext = _common.read_text(prof)
        _common.write_text(prof, ptext.rstrip("\n").rstrip("- ").rstrip() + "\n" + "\n".join(f"- {k}" for k in keep) + "\n")
    if "status" in header:
        cells[header.index("status")] = f"promoted to people/{person.slug} on {today.isoformat()}"
    else:
        cells[-1] = f"{cells[-1]} (promoted to people/{person.slug})"
    new_row = "| " + " | ".join(cells) + " |"
    _common.write_text(path, text.replace(row, new_row, 1))
    return person


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--today", help=argparse.SUPPRESS)
    ap.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("overdue")
    p = sub.add_parser("add")
    p.add_argument("name")
    p.add_argument("--type", required=True)
    p.add_argument("--cadence", type=int)
    p.add_argument("--channel")
    p = sub.add_parser("line")
    p.add_argument("person")
    p.add_argument("text", nargs="+")
    p.add_argument("--tag", required=True, choices=list(_people.TAGS))
    p.add_argument("--from", dest="source", default="hq")
    p = sub.add_parser("log")
    p.add_argument("person")
    p.add_argument("summary", nargs="+")
    p.add_argument("--date")
    p = sub.add_parser("done")
    p.add_argument("person")
    p.add_argument("number", type=int)
    p = sub.add_parser("context")
    p.add_argument("person")
    p = sub.add_parser("promote")
    p.add_argument("name")
    p.add_argument("--type", required=True)
    p.add_argument("--cadence", type=int)
    args = ap.parse_args(argv)
    _common.safe_stdout()
    root, today = args.root.resolve(), _common.today(args.today)
    try:
        if args.cmd == "list":
            rows = [_people.touchpoint(p, today) for p in _people.people(root)]
            if args.json:
                print(json.dumps(rows, indent=2, ensure_ascii=False))
            elif not rows:
                print("No people yet. Add one: python tools/people.py add \"Name\" --type mentor")
            for r in rows if not args.json else []:
                flag = f"OVERDUE by {r['overdue_by_days']}d" if r["overdue"] else "ok"
                print(f"{r['slug']:<24} {r['type']:<28} last {r['last_contact'] or '-'} "
                      f"({r['days_since']}d, every {r['cadence_days']}d) {flag} · open {r['open']} "
                      f"· I owe {len(r['i_owe_them'])}")
        elif args.cmd == "overdue":
            rows = [r for r in (_people.touchpoint(p, today) for p in _people.people(root))
                    if r["overdue"] or r["i_owe_them"]]
            if args.json:
                print(json.dumps(rows, indent=2, ensure_ascii=False))
            else:
                if not rows:
                    print("No overdue touchpoints and nothing you owe anyone.")
                for r in rows:
                    if r["overdue"]:
                        print(f"{r['name']}: last contact {r['last_contact']}, {r['overdue_by_days']} day(s) past "
                              f"the {r['cadence_days']}-day rhythm")
                    for owe in r["i_owe_them"]:
                        print(f"{r['name']}: you owe them: {owe}")
        elif args.cmd == "add":
            person = add(root, args.name, args.type, args.cadence, args.channel, today)
            print(f"Added people/{person.slug}/ ({person.type}, every {person.cadence_days} days). "
                  "people/ is private and never committed.")
        elif args.cmd == "line":
            print("Added:", add_line(root, args.person, args.tag, " ".join(args.text), args.source, today))
        elif args.cmd == "log":
            day = _common.today(args.date) if args.date else today
            print("Logged:", add_log(root, args.person, " ".join(args.summary), day))
        elif args.cmd == "done":
            print("Done:", mark_done(root, args.person, args.number, today))
        elif args.cmd == "context":
            data = context(root, args.person, today)
            if args.json:
                print(json.dumps(data, indent=2, ensure_ascii=False))
            else:
                p, tp = data["person"], data["touchpoint"]
                print(f"# {p['name']} ({p['type']}) · via {p['channel']} · every {p['cadence_days']} days")
                print(f"Last contact: {tp['last_contact'] or '-'} ({tp['days_since']} days ago)"
                      + (" · OVERDUE" if tp["overdue"] else ""))
                for tag, lines in data["open_lines"].items():
                    print(f"\n## {tag}")
                    print("\n".join(f"- {l}" for l in lines))
                for title, key in (("Recent log", "recent_log"), ("Notes", "notes"),
                                   ("Related lane items", "related_lane_items"), ("Prep checklist", "prep_checklist")):
                    if data[key]:
                        print(f"\n## {title}")
                        print("\n".join(f"- {l}" for l in data[key]))
        elif args.cmd == "promote":
            person = promote(root, args.name, args.type, args.cadence, today)
            print(f"Promoted to people/{person.slug}/; the networking row is kept and marked as promoted.")
        return 0
    except _people.PeopleError as exc:
        print(f"people error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
