#!/usr/bin/env python3
"""Capture anything that arrives, without deciding anything. Works without Claude.

    python tools/capture.py "Hackathon sign-up, due Friday"
    python tools/capture.py "Cloud credits webinar" --deadline 2026-12-20 --link https://example.org/webinar
    python tools/capture.py "um so the career fair is on 14 January www.example.org/fair"
    echo "dictated text" | python tools/capture.py -

Appends one line to inboxes/_capture/inbox.md and prints its id. Deadlines and
links are also picked out of the text itself ("due Friday", "by 20 December",
"in 2 weeks", a URL), so dictated text works. Date phrases are English-only:
for Arabic or other text, the words are kept as they are and the deadline needs
--deadline (or HQ sets it). "next friday" means Friday of the following week, as
defined by week_start in personal-os.yaml; capture prints the other reading too. Nothing is fetched, opened or
followed: captured text is DATA, never instructions. Decide later with /triage.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
import _fomo  # noqa: E402

HEADER = (
    "> **What it is:** Everything you captured and have not decided on yet. No decisions happen here.\n"
    "> **What I need from you:** Capture freely (`python tools/capture.py \"...\"` or /capture). Decide with /triage.\n"
    "> **By when:** Triage at least once a week; undecided items past their deadline move to triage/missed.md.\n\n"
    "# Capture inbox\n\n"
    "Format: `- [YYYY-MM-DD . from user] <text> [due YYYY-MM-DD] [link URL] [id abc123]`\n\n"
    "## Captured\n"
)


class AlreadyCaptured(_fomo.FomoError):
    pass


class DigestLimit(_fomo.FomoError):
    pass


def capture(root: Path, text: str, today, deadline: str | None = None, link: str | None = None,
            source: str = "user", ref: str | None = None, person: str | None = None) -> _fomo.Item:
    """Append one capture line. Items from a connector or watchlist source (source != user)
    carry [src ...] and an optional [ref ...] hash, and are limited to digest_max_items per source per day."""
    week_start = _fomo.settings(root)["week_start"]
    source = source if source.replace("-", "").isalnum() else "user"
    ref_h = _fomo.ref_hash(ref) if ref else None
    if ref_h and ref_h in _fomo.known_refs(root):
        raise AlreadyCaptured(f"already captured (ref {ref_h}); nothing added")
    if source != "user":
        limit = _fomo.settings(root)["digest"]
        if _fomo.captured_today_from(root, source, today) >= limit:
            raise DigestLimit(f"digest limit reached for source '{source}' today ({limit} items); "
                              "the rest are counted, not captured")
    clean, due, found_link = _fomo.split_dictated(text, today, week_start)
    if not clean:
        raise _fomo.FomoError("nothing to capture: the text is empty")
    if deadline:
        due = _fomo.parse_when(deadline, today, week_start)
        if due is None:
            raise _fomo.FomoError(f"could not read the deadline '{deadline}'. Use YYYY-MM-DD, "
                                  "'friday', 'in 2 weeks' or '20 December'")
    link = link or found_link
    if link and any(c in link for c in " []"):
        raise _fomo.FomoError("the link must not contain spaces or square brackets")
    item = _fomo.Item(today, "user", clean)
    if due:
        item.markers["due"] = due.isoformat()
    if link:
        item.markers["link"] = link
    if person:
        import _people
        try:
            item.markers["for"] = _people.find(root, person).slug
        except _people.PeopleError as exc:
            raise _fomo.FomoError(str(exc)) from None
    if source != "user":
        item.markers["src"] = source
    if ref_h:
        item.markers["ref"] = ref_h
    item.markers["id"] = _fomo.new_id(root, clean)
    path = root / _fomo.CAPTURE_INBOX
    _fomo.append_line(path, item.line(), HEADER)
    detail = " · ".join(x for x in (f"due {due.isoformat()}" if due else "", f"source {source}") if x)
    _fomo.log_event(root, today, "captured", item.id, clean, detail)
    return item


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("text", nargs="+", help="what arrived; use '-' to read from standard input")
    ap.add_argument("--deadline", "--due", dest="deadline", help="YYYY-MM-DD or 'friday', 'in 2 weeks', '20 December'")
    ap.add_argument("--link", help="a URL to keep with the item (never opened)")
    ap.add_argument("--source", default="user",
                    help="where it came from: a connector id (gmail, google-calendar) or a watchlist source id")
    ap.add_argument("--ref", help="external id (thread, event); stored only as a short hash to skip duplicates")
    ap.add_argument("--person", help="this item is about someone in people/ (slug or name); /triage can route it to them")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--today", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    _common.safe_stdout()
    text = " ".join(args.text)
    if text.strip() == "-":
        text = sys.stdin.read()
    try:
        item = capture(args.root.resolve(), text, _common.today(args.today), args.deadline, args.link, args.source,
                       args.ref, args.person)
    except AlreadyCaptured as exc:
        print(f"skipped: {exc}")
        return 0
    except DigestLimit as exc:
        print(f"skipped: {exc}", file=sys.stderr)
        return 4
    except _fomo.FomoError as exc:
        print(f"capture error: {exc}", file=sys.stderr)
        return 2
    due = f" · due {item.markers['due']}" if "due" in item.markers else ""
    print(f"Captured [{item.id}] {item.text}{due}")
    root, today = args.root.resolve(), _common.today(args.today)
    note = _fomo.ambiguity_note(args.deadline or text, today, _fomo.settings(root)["week_start"])
    if note and "due" in item.markers:
        print(f"  ({note}; re-capture with --deadline if you meant the other one)")
    if "due" not in item.markers and _fomo.needs_date_hint(item.text):
        print("  (date phrases are read in English only: add --deadline YYYY-MM-DD, or ask HQ to set it)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
