"""People layer helpers (standard library only). Used by setup.py, tools/people.py and inbox_status.py.

A person lives in people/<slug>/ with three files:
- profile.md  name, relationship type, preferred channel, cadence (days), since, notes
- inbox.md    open lines for this person only: - [date . from <src>] [tag] <what>
- log.md      dated one-line summaries: - YYYY-MM-DD · <what happened>

people/ is private: gitignored, and the pre-commit check blocks it. Only HQ writes here.
Nothing in this module infers anything about a person; it reads only what the user wrote.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path

try:
    from . import _common, _render, _yaml  # type: ignore
except ImportError:  # pragma: no cover
    import _common  # type: ignore
    import _render  # type: ignore
    import _yaml  # type: ignore

PEOPLE_DIR = "people"
TEMPLATES_DIR = "people/_TEMPLATES"
TAGS = ("to-discuss", "i-owe-them", "they-owe-me", "waiting-on")
FIELD_RE = {
    "type": re.compile(r"^- Relationship:\s*([a-z0-9-]+)\s*$", re.M),
    "channel": re.compile(r"^- Preferred channel:\s*(.*?)\s*$", re.M),
    "cadence_days": re.compile(r"^- Cadence \(days\):\s*(\d+)\s*$", re.M),
    "since": re.compile(r"^- Since:\s*(\d{4}-\d{2}-\d{2})\s*$", re.M),
}
NAME_RE = re.compile(r"^# (.+?)\s*$", re.M)
LOG_RE = re.compile(r"^- (\d{4}-\d{2}-\d{2}) · (.+)$")


class PeopleError(Exception):
    pass


@dataclass
class Person:
    slug: str
    name: str
    type: str
    channel: str
    cadence_days: int
    since: dt.date | None
    folder: Path


def people_types(root: Path) -> dict[str, dict]:
    folder = root / "people_types"
    return {p.stem: _yaml.load_file(p) for p in sorted(folder.glob("*.yaml"))} if folder.is_dir() else {}


def person_dirs(root: Path) -> list[Path]:
    base = root / PEOPLE_DIR
    if not base.is_dir():
        return []
    return [p for p in sorted(base.iterdir()) if p.is_dir() and not p.name.startswith("_")
            and (p / "profile.md").exists()]


def load_person(folder: Path) -> Person:
    text = _common.read_text(folder / "profile.md")
    get = lambda k: (FIELD_RE[k].search(text).group(1) if FIELD_RE[k].search(text) else "")  # noqa: E731
    name_m = NAME_RE.search(text)
    try:
        cadence = int(get("cadence_days") or 0)
    except ValueError:
        cadence = 0
    since = get("since")
    return Person(folder.name, name_m.group(1) if name_m else folder.name, get("type") or "?", get("channel"),
                  cadence, _common.parse_date(since) if since else None, folder)


def people(root: Path) -> list[Person]:
    return [load_person(d) for d in person_dirs(root)]


def find(root: Path, ref: str) -> Person:
    """A person by slug or by name. Opens ONLY that person's folder: a name maps to its slug
    (the folder is named after it), so no other person's files are read to find someone."""
    slug = _common.slugify(ref)
    folder = root / PEOPLE_DIR / slug
    if slug.startswith("_") or not (folder / "profile.md").is_file():
        raise PeopleError(f"no person '{ref}' in people/ (see python tools/people.py list for the exact names)")
    return load_person(folder)


def log_entries(person: Person) -> list[tuple[dt.date, str]]:
    path = person.folder / "log.md"
    if not path.exists():
        return []
    out = []
    for raw in _common.read_text(path).splitlines():
        m = LOG_RE.match(raw)
        if m:
            try:
                out.append((_common.parse_date(m.group(1)), m.group(2)))
            except ValueError:
                continue
    return sorted(out)


def inbox_lines(person: Person) -> list[_common.InboxLine]:
    path = person.folder / "inbox.md"
    if not path.exists():
        return []
    lines = []
    for raw in _common.read_text(path).splitlines():
        if _common.looks_like_item(raw):
            item = _common.parse_inbox_line(raw)
            if item:
                lines.append(item)
    return lines


def touchpoint(person: Person, today: dt.date) -> dict:
    """Last contact (newest log date, else the 'since' date) and whether the cadence is exceeded."""
    entries = log_entries(person)
    last = entries[-1][0] if entries else person.since
    days = (today - last).days if last else None
    overdue = bool(person.cadence_days and days is not None and days > person.cadence_days)
    open_lines = [l for l in inbox_lines(person) if not l.is_done]
    return {
        "slug": person.slug, "name": person.name, "type": person.type, "cadence_days": person.cadence_days,
        "last_contact": last.isoformat() if last else None, "days_since": days, "overdue": overdue,
        "overdue_by_days": (days - person.cadence_days) if overdue else 0,
        "open": len(open_lines),
        "i_owe_them": [l.what.replace("[i-owe-them]", "").strip() for l in open_lines if l.tag == "i-owe-them"],
    }


# ----------------------------------------------------------------- creating files
def render_files(root: Path, name: str, type_id: str, cadence: int | None, channel: str | None,
                 today: dt.date, strings: dict) -> dict[str, str]:
    """Return {relative path: text} for a new person. Does not write anything."""
    types = people_types(root)
    if type_id not in types:
        raise PeopleError(f"unknown relationship type '{type_id}'. Available: {', '.join(types)}")
    t = types[type_id]
    slug = _common.slugify(name)
    if slug.startswith("_"):
        raise PeopleError("a name must start with a letter or digit")
    cadence = int(cadence or t["default_cadence_days"])
    if not 1 <= cadence <= 365:
        raise PeopleError("cadence must be between 1 and 365 days")
    person = {"name": name.strip().replace("\n", " ")[:80], "type": type_id,
              "channel": (channel or t["suggested_channels"][0]).strip()[:40], "cadence_days": cadence,
              "since": today.isoformat(), "sections": ", ".join(t["inbox_sections"])}
    ctx = {"t": strings, "person": person, "today": today.isoformat()}
    out = {}
    lang = str(strings.get("language", "en"))
    for kind in ("profile", "inbox", "log"):
        tmpl = _common.read_text(_common.template_path(root, f"people/{kind}.md", lang))
        out[f"{PEOPLE_DIR}/{slug}/{kind}.md"] = _render.render(tmpl, ctx, f"people/{kind}.md")
    return out


def template_files(root: Path, strings: dict) -> dict[str, str]:
    """people/_TEMPLATES/: blank copies (the only part of people/ that may be committed)."""
    person = {"name": "(Name)", "type": "(relationship type)", "channel": "(email, chat ...)",
              "cadence_days": "(days)", "since": "(YYYY-MM-DD)", "sections": ", ".join(TAGS)}
    ctx = {"t": strings, "person": person, "today": "(YYYY-MM-DD)"}
    lang = str(strings.get("language", "en"))
    return {f"{TEMPLATES_DIR}/{kind}.md": _render.render(_common.read_text(_common.template_path(root, f"people/{kind}.md", lang)),
                                                         ctx, f"people/{kind}.md")
            for kind in ("profile", "inbox", "log")}
