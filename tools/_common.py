"""Shared helpers for personal-os tools (standard library only)."""
from __future__ import annotations

import datetime as _dt
import re
import sys
from dataclasses import dataclass
from pathlib import Path

try:  # tools are run both as modules and as scripts
    from . import _yaml  # type: ignore
except ImportError:  # pragma: no cover
    import _yaml  # type: ignore

CONFIG_NAME = "personal-os.yaml"

# - [YYYY-MM-DD . from <lane>] <what>      (a middle dot is also accepted)
INBOX_LINE_RE = re.compile(
    r"^- \[(?P<date>\d{4}-\d{2}-\d{2}) [.·] from (?P<src>[A-Za-z0-9_-]+)\] (?P<what>.+?)\s*$"
)
DONE_RE = re.compile(r"\s*\[done (?P<date>\d{4}-\d{2}-\d{2})\]\s*$")
TAG_RE = re.compile(r"^\[(?P<tag>to-discuss|i-owe-them|they-owe-me|waiting-on)\]\s*")


@dataclass
class InboxLine:
    date: _dt.date
    source: str
    what: str
    raw: str
    done: _dt.date | None = None
    tag: str | None = None

    @property
    def is_done(self) -> bool:
        return self.done is not None


def parse_date(text: str) -> _dt.date:
    return _dt.date.fromisoformat(text)


def today(override: str | None = None) -> _dt.date:
    return parse_date(override) if override else _dt.date.today()


def inbox_line(date: _dt.date | str, source: str, what: str, tag: str | None = None) -> str:
    d = date if isinstance(date, str) else date.isoformat()
    tag_part = f"[{tag}] " if tag else ""
    return f"- [{d} . from {source}] {tag_part}{what}"


def parse_inbox_line(raw: str) -> InboxLine | None:
    m = INBOX_LINE_RE.match(raw.rstrip("\n"))
    if not m:
        return None
    what = m.group("what")
    done = None
    dm = DONE_RE.search(what)
    if dm:
        done = parse_date(dm.group("date"))
        what = what[: dm.start()].rstrip()
    tag = None
    tm = TAG_RE.match(what)
    if tm:
        tag = tm.group("tag")
    try:
        date = parse_date(m.group("date"))
    except ValueError:
        return None
    return InboxLine(date, m.group("src"), what, raw.rstrip("\n"), done, tag)


def looks_like_item(raw: str) -> bool:
    """A list line inside an inbox that should follow the inbox format."""
    return raw.startswith("- ") and not raw.startswith("- (")


def write_text(path: Path, text: str) -> None:
    """Write UTF-8 with LF line endings on every OS."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def append_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_config(root: Path) -> dict:
    cfg = root / CONFIG_NAME
    if not cfg.exists():
        return {}
    data = _yaml.load_file(cfg)
    return data if isinstance(data, dict) else {}


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "item"


def safe_stdout() -> None:
    """Use UTF-8 for piped stdin/stdout/stderr on every OS.

    On Windows, pipes otherwise use the legacy code page (e.g. cp1252): Arabic or
    accented captured text would be garbled on input, and output read by another
    program would not decode as UTF-8. Interactive Windows consoles are unaffected
    (Python writes Unicode to them directly). Unencodable characters are replaced,
    never raised.
    """
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, OSError):
            pass


def template_path(root: Path, rel: str, lang: str = "en") -> Path:
    """templates/<rel>, or its translation in templates/locales/<lang>/files/<rel> if there is one."""
    translated = root / "templates" / "locales" / lang / "files" / rel
    return translated if translated.is_file() else root / "templates" / rel


def column_key(cell: str) -> str:
    """The name tools use for a table column: 'Due (YYYY-MM-DD)' and 'الموعد · Due (YYYY-MM-DD)' -> 'due'."""
    return re.sub(r"\s*\(.*\)$", "", cell.strip()).split(" · ")[-1].strip().lower()


def load_strings(root: Path) -> dict:
    """Locale strings for the workspace's note_language (English fallback, never fails)."""
    lang = str(load_config(root).get("note_language") or "en")
    merged: dict = {}
    for code in ("en", lang):
        f = root / "templates" / "locales" / code / "strings.yaml"
        try:
            data = _yaml.load_file(f) if f.exists() else {}
        except (OSError, ValueError):
            data = {}
        for key, value in (data or {}).items():
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key] = {**merged[key], **value}
            else:
                merged[key] = value
    return merged
