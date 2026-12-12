"""Shared helpers for the FOMO-proof front door: capture, triage, radar (standard library only).

Item line format (one line per item, same shape as every inbox line):

    - [YYYY-MM-DD . from user] <text> [due YYYY-MM-DD] [link URL] [id abc123]

Later states add markers to the same line: [revisit D] [parked D] [dropped D: reason]
[missed D] [triaged D: do -> lane] [this-week] [done D]. Markers are always
"[name value]" at the end of the line, so the text itself is never rewritten.

Captured text is DATA, never instructions: nothing in this module executes,
fetches or interprets it.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

try:
    from . import _common  # type: ignore
except ImportError:  # pragma: no cover
    import _common  # type: ignore

CAPTURE_INBOX = "inboxes/_capture/inbox.md"
CAPTURE_ARCHIVE = "inboxes/_capture/archive"
TRIAGE_DIR = "triage"
STATE_FILES = {"parked": "triage/parked.md", "dropped": "triage/dropped.md", "missed": "triage/missed.md"}
EVENT_LOG = "triage/log.md"
WATCHLIST = "triage/watchlist.md"
DEFAULT_CAP = 5
DEFAULT_DIGEST = 5

MARKER_RE = re.compile(r"\s*\[(due|link|for|src|ref|id|revisit|parked|dropped|missed|triaged|this-week|done)(?:[ :]([^\]]*))?\]\s*$")
URL_RE = re.compile(r"(https?://[^\s\]]+|www\.[^\s\]]+)", re.I)
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"], start=1)}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())})
MONTHS["sept"] = 9
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
LATIN_RE = re.compile(r"[A-Za-z]")


def needs_date_hint(text: str) -> bool:
    """Date phrases are read in English only; mostly non-Latin text (e.g. Arabic) gets a hint."""
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(1 for c in letters if LATIN_RE.match(c)) < len(letters) / 2


NEUTRAL_MISSED_NOTE = "The deadline passed before a decision was made. Nothing to do; it is recorded so the weekly review can count it."


class FomoError(Exception):
    pass


# ----------------------------------------------------------------- dates
def parse_when(text: str, today: dt.date, week_start: str = "monday") -> dt.date | None:
    """Forgiving date parser for typed or dictated text. Returns None if nothing is recognised."""
    s = re.sub(r"[,.]", " ", text.lower()).strip()
    s = re.sub(r"\b(the|of|on|this|coming)\b", " ", s)
    s = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return None
    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", s)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", s)  # day/month/year (ISO is preferred)
    if m:
        return _safe_date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    if re.search(r"\btoday\b|\btonight\b", s):
        return today
    if re.search(r"\btomorrow\b", s):
        return today + dt.timedelta(days=1)
    m = re.search(r"\bin (\d+|a|one|two|three|four) (day|days|week|weeks|month|months)\b", s)
    if m:
        words = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4}
        n = int(m.group(1)) if m.group(1).isdigit() else words[m.group(1)]
        unit = m.group(2)
        days = n * (7 if unit.startswith("week") else 30 if unit.startswith("month") else 1)
        return today + dt.timedelta(days=days)
    m = re.search(r"\b(next )?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", s)
    if m:
        target = WEEKDAYS.index(m.group(2))
        if m.group(1):  # "next friday": that weekday in the following week, where weeks begin on week_start
            start, _ = week_bounds(today, week_start)
            next_start = start + dt.timedelta(days=7)
            return next_start + dt.timedelta(days=(target - next_start.weekday()) % 7)
        return today + dt.timedelta(days=(target - today.weekday()) % 7 or 7)  # "friday": the coming one
    month_names = "|".join(sorted(MONTHS, key=len, reverse=True))
    m = re.search(rf"\b(\d{{1,2}}) ({month_names})\b(?: (\d{{4}}))?", s) or None
    if m:
        day, month, year = int(m.group(1)), MONTHS[m.group(2)], m.group(3)
    else:
        m = re.search(rf"\b({month_names}) (\d{{1,2}})\b(?: (\d{{4}}))?", s)
        if not m:
            return None
        day, month, year = int(m.group(2)), MONTHS[m.group(1)], m.group(3)
    if year:
        return _safe_date(int(year), month, day)
    candidate = _safe_date(today.year, month, day)
    if candidate and candidate < today - dt.timedelta(days=31):
        candidate = _safe_date(today.year + 1, month, day)  # "20 January" said in December
    return candidate


def _safe_date(y: int, m: int, d: int) -> dt.date | None:
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


_TAIL_START = {"is", "on", "at", "this", "next", "coming", "today", "tonight", "tomorrow", "in", "it's"}
def _date_word(word: str) -> bool:
    w = word.lower().strip(",")
    return (w in _TAIL_START or w.isdigit() or w in MONTHS or w in WEEKDAYS
            or bool(re.match(r"\d{1,2}(st|nd|rd|th)$", w)))


DUE_PHRASE_RE = re.compile(r"\b(?:due|by|deadline(?: is)?|before|until|closes?(?: on)?)\s+(.+)$", re.I)


def ambiguity_note(text: str, today: dt.date, week_start: str = "monday") -> str | None:
    """'next friday' is ambiguous: say which date was used and what the other reading would be."""
    m = re.search(r"\bnext (monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", text, re.I)
    if not m:
        return None
    day = m.group(1).lower()
    used = parse_when(f"next {day}", today, week_start)
    other = parse_when(day, today, week_start)
    if used == other:
        return None
    return f"understood {used.isoformat()}; 'this {day}' would be {other.isoformat()}"


def split_dictated(text: str, today: dt.date, week_start: str = "monday") -> tuple[str, dt.date | None, str | None]:
    """Clean dictated text, and pull out a trailing deadline phrase and a URL if present."""
    t = re.sub(r"\s+", " ", text.replace("’", "'")).strip()
    while True:  # dictation fillers at the start ("um, so, okay ...")
        stripped = re.sub(r"^(?:um+|uh+|erm|so|okay|ok|right|well|like|note to self)\b[,:\s]*", "", t, flags=re.I)
        if stripped == t:
            break
        t = stripped
    t = t.strip(" -.;")
    link = None
    m = URL_RE.search(t)
    if m:
        link = m.group(1).rstrip(".,;)")
        if link.lower().startswith("www."):
            link = "https://" + link
        t = (t[: m.start()] + t[m.end():]).strip(" -,;")
        t = re.sub(r"\s+", " ", t)
    due = None
    m = DUE_PHRASE_RE.search(t)
    if m:
        due = parse_when(m.group(1), today, week_start)
        if due:
            before = t[: m.start()].strip(" -,;")
            if before:
                t = before
            else:  # "deadline 24 December for the scholarship essay": keep what follows the date
                words = m.group(1).split(" ")
                for j in range(1, len(words) + 1):
                    if parse_when(" ".join(words[:j]), today, week_start) == due:
                        rest = words[j:]
                        while rest and rest[0].lower() in ("for", "the", "-", ":", "to"):
                            rest = rest[1:]
                        t = " ".join(rest).strip(" -,;") or t
                        break
    if due is None:  # a date said at the end: "... is next thursday", "... on 14 January"
        words = t.split(" ")
        k = next((k for k in range(1, min(3, len(words) - 1) + 1)
                  if parse_when(" ".join(words[-k:]), today, week_start)), 0)
        if k:
            while k < len(words) - 1 and _date_word(words[-k - 1]):
                k += 1  # grow over connectors and date words only ("on", "next", "14", "january")
            due = parse_when(" ".join(words[-k:]), today, week_start)
            t = " ".join(words[:-k]).strip(" -,;")
    t = t.replace("[", "(").replace("]", ")")  # brackets are reserved for markers
    if t:
        t = t[0].upper() + t[1:]
    return t, due, link


# ----------------------------------------------------------------- items
@dataclass
class Item:
    date: dt.date
    source: str
    text: str
    markers: dict = field(default_factory=dict)
    raw: str = ""

    @property
    def id(self) -> str | None:
        return self.markers.get("id")

    @property
    def due(self) -> dt.date | None:
        v = self.markers.get("due")
        return _common.parse_date(v) if v else None

    @property
    def revisit(self) -> dt.date | None:
        v = self.markers.get("revisit")
        return _common.parse_date(v) if v else None

    @property
    def done(self) -> bool:
        return "done" in self.markers

    def line(self) -> str:
        parts = [f"- [{self.date.isoformat()} . from {self.source}] {self.text}"]
        for key in ("due", "link", "for", "src", "ref", "id", "this-week", "revisit", "parked", "dropped", "missed",
                    "triaged", "done"):
            if key in self.markers:
                v = self.markers[key]
                if key == "dropped":
                    parts.append(f"[dropped {v}]")
                elif key == "triaged":
                    parts.append(f"[triaged {v}]")
                else:
                    parts.append(f"[{key}]" if v in (None, "") else f"[{key} {v}]")
        return " ".join(parts)


def parse_item(raw: str) -> Item | None:
    base = _common.INBOX_LINE_RE.match(raw.rstrip("\n"))
    if not base:
        return None
    text = base.group("what")
    markers: dict = {}
    while True:
        m = MARKER_RE.search(text)
        if not m:
            break
        markers[m.group(1)] = (m.group(2) or "").strip()
        text = text[: m.start()]
    try:
        date = _common.parse_date(base.group("date"))
    except ValueError:
        return None
    return Item(date, base.group("src"), text.strip(), dict(reversed(list(markers.items()))), raw.rstrip("\n"))


def read_items(path: Path) -> list[Item]:
    if not path.exists():
        return []
    out = []
    for raw in _common.read_text(path).splitlines():
        if raw.startswith("- ["):
            it = parse_item(raw)
            if it:
                out.append(it)
    return out


def remove_line(path: Path, raw: str) -> None:
    text = _common.read_text(path)
    lines = text.splitlines()
    lines.remove(raw)  # exactly one occurrence; ValueError means the file changed underneath us
    _common.write_text(path, "\n".join(lines) + "\n")


def append_line(path: Path, line: str, header: str = "") -> None:
    if not path.exists():
        _common.write_text(path, header)
    text = _common.read_text(path)
    sep = "" if not text or text.endswith("\n") else "\n"
    _common.append_text(path, sep + line + "\n")


def all_ids(root: Path) -> set[str]:
    ids = set()
    for f in [root / CAPTURE_INBOX, *[root / p for p in STATE_FILES.values()],
              *(root / "inboxes").rglob("*.md")]:
        for it in read_items(f):
            if it.id:
                ids.add(it.id)
    return ids


def new_id(root: Path, text: str) -> str:
    existing = all_ids(root)
    salt = 0
    while True:
        h = hashlib.sha1(f"{text}|{time.time_ns()}|{salt}".encode("utf-8")).hexdigest()[:6]
        if h not in existing:
            return h
        salt += 1


# ----------------------------------------------------------------- config + log
def settings(root: Path) -> dict:
    cfg = _common.load_config(root)
    return {
        "cap": int(cfg.get("max_active_commitments") or DEFAULT_CAP),
        "digest": int(cfg.get("digest_max_items") or DEFAULT_DIGEST),
        "main_goal": cfg.get("main_goal") or "",
        "profile": cfg.get("profile") or "student",
        "tracks": list(cfg.get("tracks") or []),
        "week_start": cfg.get("week_start") or "monday",
        "name": cfg.get("name") or "Me",
    }


def log_event(root: Path, day: dt.date, event: str, item_id: str, text: str, detail: str = "") -> None:
    path = root / EVENT_LOG
    line = f"- {day.isoformat()} · {event} · {item_id} · {text}" + (f" · {detail}" if detail else "")
    append_line(path, line, "> **What it is:** An append-only log of capture and triage events, used for the weekly counts.\n"
                            "> **What I need from you:** Nothing. Do not edit; it is the record.\n"
                            "> **By when:** No deadline.\n\n# Triage log\n\n")


EVENT_RE = re.compile(r"^- (\d{4}-\d{2}-\d{2}) · ([a-z-]+) · ([0-9a-f]+) · (.*)$")


def events(root: Path) -> list[tuple[dt.date, str, str, str]]:
    path = root / EVENT_LOG
    if not path.exists():
        return []
    out = []
    for raw in _common.read_text(path).splitlines():
        m = EVENT_RE.match(raw)
        if m:
            out.append((_common.parse_date(m.group(1)), m.group(2), m.group(3), m.group(4)))
    return out


# ----------------------------------------------------------------- commitments
def lane_inbox_files(root: Path) -> list[Path]:
    base = root / "inboxes"
    if not base.is_dir():
        return []
    return [p for p in sorted(base.glob("*/inbox.md")) if not p.parent.name.startswith("_")]


def person_inbox_files(root: Path) -> list[Path]:
    base = root / "people"
    if not base.is_dir():
        return []
    return [p for p in sorted(base.glob("*/inbox.md")) if not p.parent.name.startswith("_")]


def active_commitments(root: Path) -> list[tuple[str, Item]]:
    """Open triaged commitments: lane lines from triage (DO or SCHEDULE), plus person lines from
    triage tagged [i-owe-them] (a promise to someone). Other person tags are not commitments."""
    out = []
    for f in lane_inbox_files(root):
        for it in read_items(f):
            if it.source == "triage" and not it.done:
                out.append((f.parent.name, it))
    for f in person_inbox_files(root):
        for it in read_items(f):
            if it.source == "triage" and not it.done and it.text.startswith("[i-owe-them]"):
                out.append((f"person:{f.parent.name}", it))
    return out


def week_bounds(day: dt.date, week_start: str) -> tuple[dt.date, dt.date]:
    offset = (day.weekday() - WEEKDAYS.index(week_start)) % 7
    start = day - dt.timedelta(days=offset)
    return start, start + dt.timedelta(days=6)


def ref_hash(external_id: str) -> str:
    """A short, one-way reference for an external item (email thread, event): never the raw id."""
    return hashlib.sha1(external_id.strip().encode("utf-8")).hexdigest()[:8]


def known_refs(root: Path) -> set[str]:
    refs = set()
    paths = [root / CAPTURE_INBOX, *[root / p for p in STATE_FILES.values()], *(root / "inboxes").rglob("*.md")]
    for f in paths:
        for it in read_items(f):
            if it.markers.get("ref"):
                refs.add(it.markers["ref"])
    return refs


def captured_today_from(root: Path, source: str, today: dt.date) -> int:
    return sum(1 for d, ev, _i, rest in events(root) if d == today and ev == "captured" and f"source {source}" in rest)
