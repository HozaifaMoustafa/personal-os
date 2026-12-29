#!/usr/bin/env python3
"""personal-os setup: generate your lane-based workspace.

This is NOT a Python packaging script (there is nothing to pip-install).
It is a standard-library-only generator, Python 3.10+, with no network calls.

    python setup.py                         # interactive form (Lite recommended)
    python setup.py --demo                  # fictional sample workspace in ./demo-workspace
    python setup.py --answers answers.yaml  # non-interactive (YAML or JSON)
    python setup.py --upgrade               # Lite -> Full, or add lanes/tracks; never loses data
    python setup.py --dry-run ...           # show what would be written, write nothing

Re-running is safe: existing files are never overwritten. The run ends with a
report of what was created and what was skipped.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
from pathlib import Path

TEMPLATE_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(TEMPLATE_ROOT / "tools"))

import _common  # noqa: E402
import _render  # noqa: E402
import _yaml  # noqa: E402
import _fomo  # noqa: E402
import _people  # noqa: E402
import validate_data  # noqa: E402

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MAX_DEFAULT_LANES = 6
LANES_START = "<!-- personal-os:lanes:start -->"
LANES_END = "<!-- personal-os:lanes:end -->"
CONNECTORS_START = "<!-- personal-os:connectors:start -->"
CONNECTORS_END = "<!-- personal-os:connectors:end -->"

# Files and folders copied into a --target workspace so it is self-contained.
RUNTIME_ITEMS = [
    ".claude/skills", "tools", "profiles", "tracks", "lane_types", "templates",
    "connectors", "people_types", "schemas", "setup.py", "TEMPLATE_VERSION",
    ".gitignore", ".gitattributes", "START_HERE.md", "docs", "ui",
]

DEFAULT_ANSWERS: dict = {
    "name": "Me",
    "timezone": "UTC",
    "week_start": "monday",
    "mode": "lite",
    "profile": "student",
    "tracks": [],
    "shared_lanes": [],
    "connectors": [],
    "people_enabled": False,
    "people": [],
    "opus_enabled": False,
    "main_goal": None,  # default comes from the profile's default_goal
    "review_day": "friday",
    "note_language": "en",
    "stale_after_days": 14,
    "max_parallel_agents": 3,
    "max_active_commitments": 5,
    "digest_max_items": 5,
    "write_guard": "on",
    "personal_data_in_git": False,
    "focus": None,  # only for profiles with a focus question
}
GITIGNORE_START = "# >>> personal-os: personal data (managed by setup.py) >>>"
GITIGNORE_END = "# <<< personal-os: personal data <<<"
PERSONAL_PATHS = [
    "CLAUDE.md", "HANDOFF.md", "Decision_Log.md", "Weekly_Log.md", "personal-os.yaml",
    "lanes/", "inboxes/", "triage/", "plans/", "_to_delete/", ".personal-os/",
]
DENY_RULES = [
    "Bash(rm *)", "Bash(rmdir *)", "Bash(unlink *)", "Bash(git rm *)", "Bash(git clean *)",
    "Bash(del *)", "Bash(rd *)", "PowerShell(Remove-Item *)",
]
GUARD_ARG = "${CLAUDE_PROJECT_DIR}/tools/guard.py"
KNOWN_KEYS = set(DEFAULT_ANSWERS) | {"template_version", "created", "demo", "extra_lanes"}


class SetupError(Exception):
    """A problem with the answers or the data files, shown without a traceback."""


# ---------------------------------------------------------------- data access
def template_version() -> str:
    f = TEMPLATE_ROOT / "TEMPLATE_VERSION"
    return f.read_text(encoding="utf-8").strip() if f.exists() else "0.0.0"


def available(kind: str) -> list[str]:
    folder = TEMPLATE_ROOT / kind
    return sorted(p.stem for p in folder.glob("*.yaml")) if folder.is_dir() else []


_VALIDATED: dict[Path, dict] = {}


def load_data(kind: str, item_id: str) -> dict:
    """Load a data file and validate it against schemas/ (cached per run)."""
    path = TEMPLATE_ROOT / kind / f"{item_id}.yaml"
    if not path.exists():
        choices = ", ".join(available(kind)) or "(none shipped yet)"
        raise SetupError(f"unknown {kind[:-1]} '{item_id}'. Available: {choices}")
    if path not in _VALIDATED:
        errors = validate_data.Validator(TEMPLATE_ROOT).validate_file(path)
        if errors:
            raise SetupError("invalid data file. Fix it, then run `python tools/validate_data.py`:\n  "
                             + "\n  ".join(errors))
        _VALIDATED[path] = _yaml.load_file(path)
    return _VALIDATED[path]


def load_template(rel: str, lang: str = "en") -> str:
    path = _common.template_path(TEMPLATE_ROOT, rel, lang)
    if not path.exists():
        raise SetupError(f"missing template: templates/{rel}")
    return path.read_text(encoding="utf-8")


def _deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, value in over.items():
        out[key] = _deep_merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def load_locale(lang: str) -> dict:
    """English is the complete base; other locales override any subset of keys."""
    folder = TEMPLATE_ROOT / "templates" / "locales"
    if not (folder / lang / "strings.yaml").exists():
        raise SetupError(f"unknown note_language '{lang}'. Available: {', '.join(available_locales())}")
    base = _yaml.load_file(folder / "en" / "strings.yaml")
    return base if lang == "en" else _deep_merge(base, _yaml.load_file(folder / lang / "strings.yaml"))


def available_locales() -> list[str]:
    folder = TEMPLATE_ROOT / "templates" / "locales"
    return sorted(p.parent.name for p in folder.glob("*/strings.yaml"))


def load_answers_file(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
    else:
        data = _yaml.loads(text, name=str(path))
    if not isinstance(data, dict):
        raise SetupError(f"{path} must contain a mapping of answers")
    return data


# ----------------------------------------------------------------- answers
def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return list(value)


def normalize(raw: dict) -> tuple[dict, list[str]]:
    """Validate answers and fill defaults. Returns (answers, warnings)."""
    warnings: list[str] = []
    errors = validate_data.Validator(TEMPLATE_ROOT).validate_answers(raw)
    if errors:
        raise SetupError("invalid answers:\n  " + "\n  ".join(errors))
    a = dict(DEFAULT_ANSWERS)
    a.update({k: v for k, v in raw.items() if k in KNOWN_KEYS and v is not None})
    for key in ("tracks", "shared_lanes", "connectors"):
        a[key] = _as_list(a[key])
    a["extra_lanes"] = _as_list(a.get("extra_lanes"))
    a["people"] = list(a.get("people") or [])

    a["mode"] = str(a["mode"]).lower()
    if a["mode"] not in ("lite", "full"):
        raise SetupError("mode must be 'lite' or 'full'")
    for key in ("week_start", "review_day"):
        a[key] = str(a[key]).lower()
        if a[key] not in WEEKDAYS:
            raise SetupError(f"{key} must be a weekday name, got '{a[key]}'")
    if str(a["profile"]) not in available("profiles"):
        raise SetupError(f"unknown profile '{a['profile']}'. Available: {', '.join(available('profiles'))}")
    profile = load_data("profiles", a["profile"])
    if not a.get("main_goal"):
        a["main_goal"] = profile["default_goal"]
    if profile.get("focus"):
        a["focus"] = a.get("focus") or profile["focus"]["default"]
    if not a["tracks"]:
        tracks = available("tracks")
        if not tracks:
            raise SetupError("no tracks found in tracks/")
        a["tracks"] = [tracks[0]]
        warnings.append(f"no track chosen; using '{tracks[0]}'")
    for track in a["tracks"]:
        load_data("tracks", track)
    if a["note_language"] not in available_locales():
        raise SetupError(f"note_language must be one of: {', '.join(available_locales())}")
    try:
        a["stale_after_days"] = int(a["stale_after_days"])
        a["max_parallel_agents"] = int(a["max_parallel_agents"])
    except (TypeError, ValueError):
        raise SetupError("stale_after_days and max_parallel_agents must be numbers") from None
    if a["stale_after_days"] < 1:
        raise SetupError("stale_after_days must be at least 1")
    if not 1 <= a["max_parallel_agents"] <= 3:
        raise SetupError("max_parallel_agents must be between 1 and 3")
    a["max_active_commitments"] = int(a["max_active_commitments"])
    a["digest_max_items"] = int(a["digest_max_items"])
    a["write_guard"] = str(a["write_guard"]).lower()
    if a["write_guard"] not in ("on", "off"):
        raise SetupError("write_guard must be 'on' or 'off'")
    a["personal_data_in_git"] = bool(a["personal_data_in_git"])

    if a["mode"] == "lite":
        dropped = [k for k in ("shared_lanes", "connectors", "people") if a[k]]
        if dropped or a["people_enabled"] or a["opus_enabled"]:
            warnings.append("Lite mode: shared lanes, connectors, People layer and Opus are off "
                            "(run `python setup.py --upgrade` for Full)")
        a.update(shared_lanes=[], connectors=[], people_enabled=False, people=[], opus_enabled=False)
    for lane in a["shared_lanes"]:
        lt = load_data("lane_types", lane)
        if not lt.get("shared"):
            raise SetupError(f"'{lane}' is not a shared lane")
    for conn in a["connectors"]:
        load_data("connectors", conn)
    a["people_enabled"] = bool(a["people_enabled"])
    a["opus_enabled"] = bool(a["opus_enabled"])
    if a["people"] and not a["people_enabled"]:
        warnings.append("people listed but people_enabled is false; ignoring people")
        a["people"] = []
    owners = validate_data.Validator(TEMPLATE_ROOT).owners(
        lanes_for(a), load_data("profiles", a["profile"]).get("shared_lane_views") or {}, "applications")
    if len(owners) > 1:
        raise SetupError(f"two lanes would own application records ({', '.join(owners)}); "
                         "keep one of them (see PROTOCOL.md, 'One owner per record')")
    return a, warnings


def lanes_for(a: dict) -> list[str]:
    profile = load_data("profiles", a["profile"])
    base = profile["lanes"]
    if a["mode"] == "lite":
        focus = profile.get("focus")
        base = focus["options"][a.get("focus") or focus["default"]]["lite_lanes"] if focus else profile["lite_lanes"]
    lanes: list[str] = []
    for lane in list(base) + list(a["shared_lanes"]) + list(a.get("extra_lanes", [])):
        if lane not in lanes:
            lanes.append(lane)
    return lanes


def merge_for_upgrade(existing: dict, new: dict) -> tuple[dict, list[str]]:
    """Combine a saved config with new answers. Only additions are allowed."""
    notes: list[str] = []
    merged = dict(existing)
    for key, value in new.items():
        if key in ("tracks", "shared_lanes", "connectors", "extra_lanes"):
            combined = list(_as_list(existing.get(key)))
            for item in _as_list(value):
                if item not in combined:
                    combined.append(item)
            merged[key] = combined
        elif key == "people":
            names = {p.get("name") for p in existing.get("people") or []}
            merged["people"] = list(existing.get("people") or []) + [
                p for p in value or [] if p.get("name") not in names]
        elif key == "mode":
            if existing.get("mode") == "full" and value == "lite":
                notes.append("kept Full mode: going back to Lite is not automatic (nothing is removed)")
            else:
                merged["mode"] = value
        elif key == "profile" and existing.get("profile") and value != existing.get("profile"):
            notes.append(f"kept profile '{existing['profile']}': use /switch-profile to change profile")
        else:
            merged[key] = value
    return merged, notes


# ------------------------------------------------------------------ writing
class Writer:
    """Creates files under target. Never overwrites; records every outcome."""

    def __init__(self, target: Path, dry_run: bool):
        self.target = target
        self.dry_run = dry_run
        self.created: list[str] = []
        self.skipped: list[str] = []
        self.updated: list[str] = []
        self.warnings: list[str] = []

    def path(self, rel: str) -> Path:
        return self.target.joinpath(*rel.split("/"))

    def exists(self, rel: str) -> bool:
        return self.path(rel).exists()

    def write(self, rel: str, text: str) -> bool:
        p = self.path(rel)
        if rel in self.created:
            return False  # written earlier in this run (e.g. a demo file replacing the template): not a skip
        if p.exists():
            self.skipped.append(rel)
            return False
        if not text.endswith("\n"):
            text += "\n"
        if not self.dry_run:
            _common.write_text(p, text)
        self.created.append(rel)
        return True

    def keep_dir(self, rel: str) -> None:
        self.write(f"{rel}/.gitkeep", "")

    def copy_file(self, src: Path, rel: str) -> None:
        p = self.path(rel)
        if p.exists():
            self.skipped.append(rel)
            return
        if not self.dry_run:
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, p)
        self.created.append(rel)

    def append(self, rel: str, text: str) -> None:
        if not self.dry_run:
            _common.append_text(self.path(rel), text)
        if rel not in self.created and rel not in self.updated:
            self.updated.append(rel)  # appending to a file created in this run is part of creating it

    def replace_region(self, rel: str, start: str, end: str, body: str) -> None:
        """Refresh a machine-owned region between markers; the rest is untouched."""
        p = self.path(rel)
        if not p.exists() or rel in self.created:
            return
        text = _common.read_text(p)
        i, j = text.find(start), text.find(end)
        if i < 0 or j < i:
            return
        new = text[: i + len(start)] + "\n" + body.rstrip("\n") + "\n" + text[j:]
        if new != text:
            if not self.dry_run:
                _common.write_text(p, new)
            self.updated.append(rel)

    def _backup(self, rel: str) -> None:
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        name = rel.replace("/", "_").lstrip(".")
        self.copy_file(self.path(rel), f".personal-os/history/{stamp}-{name}")

    def merge_json(self, rel: str, fresh: dict, merge) -> None:
        """Create the JSON file, or merge our entries into an existing one (never removes keys)."""
        p = self.path(rel)
        if not p.exists():
            self.write(rel, json.dumps(fresh, indent=2) + "\n")
            return
        try:
            current = json.loads(_common.read_text(p))
            if not isinstance(current, dict):
                raise ValueError("not a JSON object")
        except ValueError as exc:
            self.skipped.append(rel)
            self.warnings.append(f"{rel} is not valid JSON ({exc}); left unchanged. "
                                 "Add the personal-os guard and deny rules by hand (see PROTOCOL.md).")
            return
        merged = merge(json.loads(json.dumps(current)))
        if merged == current:
            self.skipped.append(rel)
            return
        self._backup(rel)
        if not self.dry_run:
            _common.write_text(p, json.dumps(merged, indent=2) + "\n")
        self.updated.append(rel)

    def ensure_block(self, rel: str, start: str, end: str, body: str) -> None:
        """Append a marked block to a file, or refresh it in place; the rest is untouched."""
        p = self.path(rel)
        block = f"{start}\n{body.rstrip()}\n{end}\n"
        if not p.exists() and rel not in self.created:
            self.write(rel, block)
            return
        text = _common.read_text(p) if p.exists() else ""
        i, j = text.find(start), text.find(end)
        if i >= 0 and j > i:
            new = text[:i] + block + text[j + len(end):].lstrip("\n")
        else:
            new = text + ("" if text.endswith("\n") or not text else "\n") + ("\n" if text else "") + block
        if new != text:
            if not self.dry_run:
                _common.write_text(p, new)
            if rel not in self.created:
                self.updated.append(rel)

    def overwrite_config(self, rel: str, text: str) -> None:
        """personal-os.yaml is setup-owned; the previous version is kept in history."""
        p = self.path(rel)
        if p.exists() and _common.read_text(p) == text:
            self.skipped.append(rel)
            return
        if p.exists():
            self._backup(rel)
            if not self.dry_run:
                _common.write_text(p, text)
            self.updated.append(rel)
        else:
            self.write(rel, text)


# ------------------------------------------------------------- rendering
def bullets(items, empty: str = "- (none)") -> str:
    items = list(items or [])
    return "\n".join(f"- {i}" for i in items) if items else empty


def render_field(value) -> str:
    """Generic Markdown for any track field, so new fields need no code."""
    if isinstance(value, dict):
        parts = []
        for key, sub in value.items():
            parts.append(f"**{str(key).replace('_', ' ').capitalize()}**\n\n{render_field(sub)}")
        return "\n\n".join(parts)
    if isinstance(value, list):
        lines = []
        for item in value:
            if isinstance(item, dict):
                label = item.get("name") or item.get("title") or ""
                extra = ", ".join(f"{k}: {v}" for k, v in item.items() if k not in ("name", "title"))
                lines.append(f"- [ ] {label}" + (f" ({extra})" if extra else ""))
            else:
                lines.append(f"- [ ] {item}")
        return "\n".join(lines) if lines else "- (none)"
    return str(value)


def week_bounds(day: dt.date, week_start: str) -> tuple[dt.date, dt.date]:
    offset = (day.weekday() - WEEKDAYS.index(week_start)) % 7
    start = day - dt.timedelta(days=offset)
    return start, start + dt.timedelta(days=6)


def week_entry(ctx: dict, start: dt.date, end: dt.date, goals: list[str], metrics: dict,
               happened=None, review=None, adjust=None) -> str:
    tmpl = load_template("root/week_entry.md")
    goal_lines = "\n".join(f"{n}. {g}" for n, g in enumerate(goals[:3], start=1)) or "1. \n2. \n3. "
    week = {
        "label": start.isoformat(), "start": start.isoformat(), "end": end.isoformat(),
        "goals": goal_lines,
        **{k: metrics.get(k, "") for k in
           ("planned", "done", "carried_over", "oldest_open_days", "overdue_touchpoints", "captured", "committed",
            "commitments_done", "parked", "dropped", "missed")},
        "letting_go": bullets(metrics.get("letting_go"), empty="- "),
    }
    text = _render.render(tmpl, {**ctx, "week": week}, "root/week_entry.md")
    for heading, items in (("### What actually happened", happened),
                           ("### Review: done / stuck and why", review),
                           ("### Adjust for next week", adjust)):
        if items:
            text = text.replace(f"{heading}\n- \n", f"{heading}\n{bullets(items)}\n", 1)
    return text


def localized_lane(lane: dict, t: dict, view: str | None, view_def: dict | None) -> dict:
    """The lane's name, purpose, brief and view in the note language (files the user reads, not agents)."""
    own = (t.get("lanes") or {}).get(lane["id"])
    if not own:
        return lane
    shown = {**(view_def or {}), **((own.get("views") or {}).get(view) or {})}
    return {**lane, "name": own.get("name", lane["name"]), "purpose": own.get("purpose", lane["purpose"]),
            "brief": {**lane["brief"], **{k: own[k] for k in ("what", "need", "by_when") if k in own}},
            "view_note": f" {t['view_heading']}: **{shown['label']}**." if view_def else "",
            "filters": "; ".join(shown.get("filters") or []) or "-"}


def write_people(w: Writer, a: dict, ctx: dict, today: dt.date) -> None:
    """People layer (Full mode, opt-in): people/_TEMPLATES/ plus one folder per listed person."""
    if not a["people_enabled"]:
        return
    root = TEMPLATE_ROOT
    for rel, text in _people.template_files(root, ctx["t"]).items():
        w.write(rel, text)
    for person in a["people"]:
        try:
            files = _people.render_files(root, person["name"], person["type"], person.get("cadence_days"),
                                         person.get("channel"), today, ctx["t"])
        except _people.PeopleError as exc:
            raise SetupError(str(exc)) from None
        for rel, text in files.items():
            w.write(rel, text)


def write_front_door(w: Writer, a: dict, ctx: dict, today: dt.date, seed: dict) -> None:
    """The FOMO-proof front door: capture inbox, triage state files, watchlist. On in every mode."""
    import hashlib

    def seed_item(entry: dict, extra: dict | None = None) -> _fomo.Item:
        captured = today - dt.timedelta(days=int(entry.get("days_ago", 0)))
        it = _fomo.Item(captured, "user", entry["text"])
        if entry.get("due_in") is not None:
            it.markers["due"] = (today + dt.timedelta(days=int(entry["due_in"]))).isoformat()
        if entry.get("link"):
            it.markers["link"] = entry["link"]
        it.markers["id"] = hashlib.sha1(entry["text"].encode("utf-8")).hexdigest()[:6]
        it.markers.update(extra or {})
        return it

    captured = [seed_item(e) for e in seed.get("captured") or []]
    parked = [seed_item(e, {"revisit": (today + dt.timedelta(days=int(e["revisit_in"]))).isoformat(),
                            "parked": (today - dt.timedelta(days=int(e.get("days_ago", 0)))).isoformat()})
              for e in seed.get("parked") or []]
    events = [f"- {it.date.isoformat()} · captured · {it.id} · {it.text}" for it in sorted(captured + parked,
                                                                                          key=lambda i: i.date)]
    events += [f"- {it.markers['parked']} · park · {it.id} · {it.text} · revisit {it.markers['revisit']}"
               for it in parked]
    rows = [f"| {s['id']} | {s['name']} | {s['type']} | {s.get('where', '-')} | {s.get('every', 'weekly')} | - |"
            for s in seed.get("watchlist") or []]
    fctx = {**ctx, "digest_max_items": a["digest_max_items"]}
    files = [
        (_fomo.CAPTURE_INBOX, "triage/capture_inbox.md", "\n".join(i.line() for i in captured)),
        ("triage/parked.md", "triage/parked.md", "\n".join(i.line() for i in parked)),
        ("triage/dropped.md", "triage/dropped.md", ""),
        ("triage/missed.md", "triage/missed.md", ""),
        ("triage/log.md", "triage/log.md", "\n".join(sorted(events))),
    ]
    for rel, tmpl, lines in files:
        w.write(rel, _render.render(load_template(tmpl, a["note_language"]), {**fctx, "seed_lines": lines}, tmpl))
    w.keep_dir(_fomo.CAPTURE_ARCHIVE)
    w.write("triage/watchlist.md", _render.render(
        load_template("triage/watchlist.md", a["note_language"]),
        {**fctx, "seed_rows": "\n".join(rows) or "| (id) | (name) | newsletter / page / channel | | weekly | |"}))


def connectors_table(a: dict) -> str:
    if not a["connectors"]:
        return ("No connectors are on. Everything works without them: paste content in and use /capture. "
                "See `python tools/check_connectors.py --all`.")
    rows = ["| Connector | Can (read-only by default) | Drafts only | Fallback |", "|---|---|---|---|"]
    for cid in a["connectors"]:
        c = load_data("connectors", cid)
        rows.append(f"| {c['name']} (`{cid}`) | {'; '.join(c['capabilities'][:2])} | "
                    f"{'; '.join(c['permissions']['drafts']) or '-'} | {c['fallback'].split('. ')[0].rstrip('.')}. |")
    rows.append("")
    rows.append("Which path is active (connector or fallback): `python tools/check_connectors.py`.")
    return "\n".join(rows)


def build_context(a: dict, lanes: list[str], today: dt.date, demo: bool) -> dict:
    profile = load_data("profiles", a["profile"])
    tracks = [load_data("tracks", t) for t in a["tracks"]]
    lane_defs = {lid: load_data("lane_types", lid) for lid in lanes}
    model_hq = "opus" if a["opus_enabled"] else "sonnet"
    rows = ["| Lane | Writes to | Inbox | Agent | Default model |", "|---|---|---|---|---|"]
    for lid in lanes:
        rows.append(f"| {lane_defs[lid]['name']} (`{lid}`) | `lanes/{lid}/` | `inboxes/{lid}/inbox.md` "
                    f"| `.claude/agents/{lid}.md` | sonnet |")
    questions = list(profile.get("weekly_prompts") or [])
    for tr in tracks:
        questions += list(tr.get("weekly_questions") or [])
    demo_section = ""
    if demo:
        demo_section = "\n" + load_template("root/demo_section.md").rstrip("\n") + "\n"
    return {
        "t": load_locale(a["note_language"]),
        "user": {k: a[k] for k in ("name", "timezone", "week_start", "main_goal", "review_day",
                                   "note_language")},
        "profile": {"id": profile["id"], "name": profile["name"]},
        "mode_label": "Lite" if a["mode"] == "lite" else "Full",
        "tracks_label": ", ".join(t["name"] for t in tracks),
        "today": today.isoformat(),
        "lanes_table": "\n".join(rows),
        "connectors_table": connectors_table(a),
        "lanes_list": "\n".join(
            f"- **{lane_defs[l]['name']}**: `lanes/{l}/` · inbox `inboxes/{l}/inbox.md`" for l in lanes),
        "lane_ids": ", ".join(lanes),
        "max_parallel_agents": a["max_parallel_agents"],
        "max_active_commitments": a["max_active_commitments"],
        "opus_enabled": "yes" if a["opus_enabled"] else "no",
        "model_hq": model_hq,
        "model_escalate": "opus" if a["opus_enabled"] else "sonnet (ask the user before using opus)",
        "stale_after_days": a["stale_after_days"],
        "alternatives": ("Full mode (shared lanes, connectors, People layer). Upgrade any time with "
                         "`python setup.py --upgrade`; nothing is lost." if a["mode"] == "lite"
                         else "Lite mode (fewer lanes, Sonnet only)."),
        "review_questions": bullets(questions),
        "demo_section": demo_section,
        "_lane_defs": lane_defs,
        "_tracks": tracks,
        "_profile": profile,
    }


def config_text(a: dict, today: dt.date) -> str:
    data = {"template_version": template_version(), "created": a.get("created") or today.isoformat()}
    data.update({k: a[k] for k in DEFAULT_ANSWERS if not (k == "focus" and a[k] is None)})
    if a.get("extra_lanes"):
        data["extra_lanes"] = list(a["extra_lanes"])
    if a.get("demo"):
        data["demo"] = True
    header = (
        "# What it is: your personal-os configuration (the answers from setup.py).\n"
        "# What I need from you: edit by hand only if you know why; prefer `python setup.py --upgrade`.\n"
        "# By when: only when something changes.\n"
    )
    return header + _yaml.dumps(data)


def generate(a: dict, target: Path, *, dry_run: bool = False, today: dt.date | None = None,
             demo_seed: dict | None = None, previous: dict | None = None) -> Writer:
    today = today or dt.date.today()
    w = Writer(target, dry_run)
    lanes = lanes_for(a)
    ctx = build_context(a, lanes, today, demo=bool(a.get("demo")))
    seed = demo_seed or {}

    # 0. runtime files so a --target workspace is self-contained
    if target.resolve() != TEMPLATE_ROOT:
        for item in RUNTIME_ITEMS:
            src = TEMPLATE_ROOT / item
            if src.is_file():
                w.copy_file(src, item)
            elif src.is_dir():
                for f in sorted(src.rglob("*")):
                    if f.is_file() and "__pycache__" not in f.parts:
                        w.copy_file(f, f.relative_to(TEMPLATE_ROOT).as_posix())

    # 1. demo files first, so the templated versions are skipped for them
    for item in seed.get("files") or []:
        w.write(item["path"], _render.render(item["content"], ctx, item["path"]))

    # 2. root files
    for name in ("CLAUDE.md", "PROTOCOL.md", "HANDOFF.md", "Decision_Log.md", "models.md"):
        w.write(name, _render.render(load_template(f"root/{name}"), ctx, f"root/{name}"))
    start, end = week_bounds(today, a["week_start"])
    weeks = []
    for past in sorted(seed.get("weeks") or [], key=lambda x: -x["weeks_ago"]):
        ps = start - dt.timedelta(weeks=past["weeks_ago"])
        weeks.append(week_entry(ctx, ps, ps + dt.timedelta(days=6), past.get("goals", []), past,
                                past.get("happened"), past.get("review"), past.get("adjust")))
    weeks.append(week_entry(ctx, start, end, [a["main_goal"]] if not seed else seed.get("goals", []), {}))
    w.write("Weekly_Log.md", _render.render(load_template("root/Weekly_Log.md"),
                                            {**ctx, "first_week": "\n".join(weeks)}, "root/Weekly_Log.md"))
    w.write("plans/README.md", _render.render(load_template("root/plans_README.md"), ctx))
    w.write("_to_delete/README.md", _render.render(load_template("root/to_delete_README.md"), ctx))
    write_front_door(w, a, ctx, today, seed)
    write_people(w, a, ctx, today)

    # 3. lanes
    seed_inbox: dict[str, list[str]] = {}
    for line in seed.get("inbox") or []:
        d = today - dt.timedelta(days=int(line["days_ago"]))
        text = line["what"]
        if line.get("due_in") is not None:
            text += f" [due {(today + dt.timedelta(days=int(line['due_in']))).isoformat()}]"
        if line.get("done_days_ago") is not None:
            text += f" [done {(today - dt.timedelta(days=int(line['done_days_ago']))).isoformat()}]"
        seed_inbox.setdefault(line["lane"], []).append(
            _common.inbox_line(d, line.get("from", "hq"), text, line.get("tag")))
    views = ctx["_profile"].get("shared_lane_views") or {}
    lang = a["note_language"]
    for lid in lanes:
        ld = ctx["_lane_defs"][lid]
        view = views.get(lid)
        view_def = (ld.get("views") or {}).get(view) if view else None
        files = list(ld.get("files") or []) + list((view_def or {}).get("files") or [])
        track_files = []
        for tr in ctx["_tracks"]:
            fields = [f for f in ld.get("track_fields") or [] if tr.get(f)]
            if fields:
                track_files.append((tr, fields))
        listed = [f"`{Path(f).name}`" for f in files] + [f"`track_{tr['id']}.md`" for tr, _ in track_files]
        lane_ctx = {**ctx, "lane": {
            "id": lid, "name": ld["name"], "purpose": ld["purpose"],
            "brief": ld.get("brief") or {"what": ld["purpose"], "need": "-", "by_when": "-"},
            "view_note": (f" {ctx['t'].get('view_heading', 'Default view')}: **{view_def['label']}**."
                          if view_def else ""),
            "filters": "; ".join((view_def or {}).get("filters") or []) or "-",
            "files_list": ", ".join(listed) or "(none yet)",
        }}
        note_ctx = {**ctx, "lane": localized_lane(lane_ctx["lane"], ctx["t"], view, view_def)}
        w.write(f"lanes/{lid}/README.md", _render.render(load_template("lane/README.md", lang), note_ctx))
        for f in files:
            w.write(f"lanes/{lid}/{Path(f).name}", _render.render(load_template(f, lang), note_ctx, f))
        for tr, fields in track_files:
            sections = "\n\n".join(
                f"## {ctx['t'].get('track_fields', {}).get(f, f.replace('_', ' ').capitalize())}\n\n"
                f"{render_field(tr[f])}" for f in fields)
            w.write(f"lanes/{lid}/track_{tr['id']}.md", _render.render(
                load_template("lane/track.md", lang),
                {**note_ctx, "track": {"id": tr["id"], "name": tr["name"], "sections": sections}}))
        lines = seed_inbox.get(lid) or []
        w.write(f"inboxes/{lid}/inbox.md", _render.render(
            load_template("lane/inbox.md", lang),
            {**note_ctx, "seed_lines": "\n".join(lines) if lines else ""}))
        w.keep_dir(f"inboxes/{lid}/archive")
        agent = ld.get("agent") or {}
        rules_text = "".join(load_template(f"rules/{r}.md") for r in agent.get("rules") or [])
        w.write(f".claude/agents/{lid}.md", _render.render(load_template("lane/agent.md"), {
            **lane_ctx, "agent": {
                "tools": ", ".join(agent.get("tools") or ["Read", "Glob", "Grep", "Edit", "Write"]),
                "model": "sonnet",
                "scope": bullets(list(agent.get("scope") or []) + list((view_def or {}).get("scope") or [])),
                "not_yours": bullets(agent.get("not_yours"), empty=""),
                "rules_text": rules_text,
            }}, "lane/agent.md"))

    w.merge_json(".claude/settings.json", settings_data(), merge_settings)
    w.merge_json(".claude/settings.local.json", local_settings_data(), merge_local_settings)
    w.ensure_block(".gitignore", GITIGNORE_START, GITIGNORE_END, gitignore_body(a))

    # 4. demo decisions, CLAUDE.md lanes region, Decision Log for upgrades, config
    for n, dec in enumerate(seed.get("decisions") or [], start=2):
        if "Decision_Log.md" in w.created:
            d = (today - dt.timedelta(days=int(dec["days_ago"]))).isoformat()
            w.append("Decision_Log.md", f"\n## D-{n:03d} · {d} · {dec['title']}\n- **Decision:** {dec['decision']}\n"
                     f"- **Why:** {dec['why']}\n- **Alternatives:** {dec.get('alternatives', '-')}\n"
                     f"- **Owner:** {a['name']}\n")
    w.replace_region("CLAUDE.md", LANES_START, LANES_END, ctx["lanes_table"])
    w.replace_region("CLAUDE.md", CONNECTORS_START, CONNECTORS_END, ctx["connectors_table"])
    if previous is not None:
        added = [l for l in lanes if l not in lanes_for(previous)]
        changes = []
        if previous.get("mode") != a["mode"]:
            changes.append(f"mode {previous.get('mode')} → {a['mode']}")
        if added:
            changes.append("added lanes: " + ", ".join(added))
        on = [c for c in a["connectors"] if c not in (previous.get("connectors") or [])]
        off = [c for c in (previous.get("connectors") or []) if c not in a["connectors"]]
        if on:
            changes.append("connectors on: " + ", ".join(on))
        if off:
            changes.append("connectors off: " + ", ".join(off))
        new_tracks = [t for t in a["tracks"] if t not in previous.get("tracks", [])]
        if new_tracks:
            changes.append("added tracks: " + ", ".join(new_tracks))
        if changes and w.exists("Decision_Log.md"):
            append_decision(w, today, "Workspace upgraded by setup.py", "; ".join(changes),
                            "Requested with `python setup.py --upgrade`. Existing files were not changed.",
                            a["name"])
    w.overwrite_config(_common.CONFIG_NAME, config_text(a, today))
    return w


def guard_handler() -> dict:
    """PreToolUse handler for tools/guard.py, using this machine's absolute interpreter path.

    Formats follow https://code.claude.com/docs/en/hooks (exec form with `args`,
    `onFailure: block`) and https://code.claude.com/docs/en/permissions.
    """
    return {"type": "command", "command": sys.executable, "args": [GUARD_ARG], "onFailure": "block"}


def _is_guard(handler: dict) -> bool:
    return any(str(x).replace("\\", "/").endswith("tools/guard.py") for x in handler.get("args", []))


def settings_data() -> dict:
    """Shared, portable project settings (safe to commit): the delete deny-list."""
    return {"permissions": {"deny": list(DENY_RULES)}}


def local_settings_data() -> dict:
    """Machine-specific settings (gitignored): the guard hook with this machine's Python path."""
    return {"hooks": {"PreToolUse": [{"matcher": "Edit|Write|MultiEdit|NotebookEdit",
                                      "hooks": [guard_handler()]}]}}


def merge_settings(current: dict) -> dict:
    """Add the deny rules to .claude/settings.json; move an older guard hook out of it."""
    deny = current.setdefault("permissions", {}).setdefault("deny", [])
    deny.extend(r for r in DENY_RULES if r not in deny)
    groups = (current.get("hooks") or {}).get("PreToolUse")
    if groups:  # Phase 1 workspaces kept the guard here; it now lives in settings.local.json
        for g in groups:
            g["hooks"] = [h for h in g.get("hooks", []) if not _is_guard(h)]
        current["hooks"]["PreToolUse"] = [g for g in groups if g.get("hooks")]
        if not current["hooks"]["PreToolUse"]:
            del current["hooks"]["PreToolUse"]
        if not current["hooks"]:
            del current["hooks"]
    return current


def merge_local_settings(current: dict) -> dict:
    """Add or repair the guard hook in .claude/settings.local.json. Never removes anything."""
    groups = current.setdefault("hooks", {}).setdefault("PreToolUse", [])
    ours = [h for g in groups for h in g.get("hooks", []) if _is_guard(h)]
    if ours:
        for h in ours:  # repair: interpreter moved, or an older entry without onFailure
            h.update(guard_handler())
    else:
        groups.append(local_settings_data()["hooks"]["PreToolUse"][0])
    return current


def gitignore_body(a: dict) -> str:
    if a["personal_data_in_git"]:
        return ("# You chose to version your notes: keep this repository PRIVATE.\n"
                "# people/ and machine-specific settings stay ignored whatever you choose.\n"
                "people/*\n!people/_TEMPLATES/\n.claude/settings.local.json\nlanes/_archived/\n.mcp.json")
    return ("# Your notes, logs and inboxes stay on this computer by default.\n"
            "# To version them, use a PRIVATE repo and set personal_data_in_git: true in personal-os.yaml,\n"
            "# then re-run `python setup.py`.\n" + "\n".join(PERSONAL_PATHS) + "\npeople/*\n!people/_TEMPLATES/\n.claude/settings.local.json\nlanes/_archived/\n.mcp.json")


def append_decision(w: Writer, today: dt.date, title: str, decision: str, why: str, owner: str) -> None:
    import re

    text = _common.read_text(w.path("Decision_Log.md"))
    nums = [int(n) for n in re.findall(r"^## D-(\d+)", text, flags=re.M)]
    n = max(nums, default=0) + 1
    w.append("Decision_Log.md", f"\n## D-{n:03d} · {today.isoformat()} · {title}\n- **Decision:** {decision}\n"
             f"- **Why:** {why}\n- **Alternatives:** -\n- **Owner:** {owner}\n")


# ------------------------------------------------------------------ interactive
def ask(prompt: str, default: str = "", choices: list[str] | None = None) -> str:
    hint = f" [{default}]" if default else ""
    if choices:
        print(f"  options: {', '.join(choices)}")
    while True:
        try:
            value = input(f"{prompt}{hint}: ").strip()
        except EOFError:
            raise SetupError("no interactive input available; use --answers answers.yaml") from None
        value = value or default
        if not choices or value in choices:
            return value
        print(f"  please pick one of: {', '.join(choices)}")


def ask_multi(prompt: str, choices: list[str], default: list[str]) -> list[str]:
    if not choices:
        return []
    print(f"  options: {', '.join(choices)}  (comma-separated, '-' for none)")
    while True:
        try:
            raw = input(f"{prompt} [{', '.join(default) or '-'}]: ").strip()
        except EOFError:
            raise SetupError("no interactive input available; use --answers answers.yaml") from None
        if not raw:
            return default
        if raw == "-":
            return []
        picked = [p.strip() for p in raw.split(",") if p.strip()]
        bad = [p for p in picked if p not in choices]
        if not bad:
            return picked
        print(f"  unknown: {', '.join(bad)}")


def interactive(existing: dict | None = None, upgrade: bool = False) -> dict:
    a: dict = dict(existing or {})
    print("\npersonal-os setup. Press Enter to accept the [default].\n")
    if not upgrade:
        a["name"] = ask("Your first name or a nickname (stays on this computer)", "Me")
        a["timezone"] = ask("Timezone (e.g. Europe/Berlin, America/New_York, UTC)", "UTC")
        a["week_start"] = ask("Week starts on", "monday", WEEKDAYS)
        print("\nLite = one profile, 2-3 lanes, no connectors, no People layer, Sonnet only (recommended).")
        print("Full = all profile lanes, shared lanes, connectors, People layer, optional Opus.")
        a["mode"] = ask("Mode", "lite", ["lite", "full"])
        a["profile"] = ask("Profile", "student", available("profiles"))
        focus = load_data("profiles", a["profile"]).get("focus")
        if focus:
            for key, opt in focus["options"].items():
                print(f"  {key}: {opt['label']}")
            a["focus"] = ask(focus["question"], focus["default"], list(focus["options"]))
        tracks = available("tracks")
        a["tracks"] = ask_multi("Track(s)", tracks, tracks[:1])
    else:
        a["mode"] = "full"
        a["tracks"] = ask_multi("Add tracks", available("tracks"), list(a.get("tracks") or []))
    if a.get("mode") == "full":
        shared = [s for s in available("lane_types") if load_data("lane_types", s).get("shared")]
        a["shared_lanes"] = ask_multi("Shared lanes", shared, list(a.get("shared_lanes") or []))
        n = len(lanes_for({**DEFAULT_ANSWERS, **a}))
        if n > MAX_DEFAULT_LANES:
            print(f"  warning: {n} lanes. More than {MAX_DEFAULT_LANES} is hard to keep up with each week.")
        a["connectors"] = ask_multi("Connectors (all optional, off by default)", available("connectors"),
                                    list(a.get("connectors") or []))
        if available("people_types"):
            a["people_enabled"] = ask("Enable the People layer? (y/n)", "n", ["y", "n"]) == "y"
            if a["people_enabled"]:
                print("  Add up to 3 people you are in regular touch with (mentor, supervisor, teammate ...).")
                print("  Their files stay on this computer. Press Enter on an empty name to stop.")
                types = available("people_types")
                a["people"] = list(a.get("people") or [])
                while len(a["people"]) < 3:
                    name = ask("  Name (or Enter to stop)", "")
                    if not name:
                        break
                    ptype = ask("  Relationship type", types[0], types)
                    default = str(load_data("people_types", ptype)["default_cadence_days"])
                    cadence = int(ask("  Keep in touch every N days", default, [str(n) for n in range(1, 366)]))
                    a["people"].append({"name": name, "type": ptype, "cadence_days": cadence})
        a["opus_enabled"] = ask("Allow Opus for HQ planning and the weekly review? (y/n)", "n",
                                ["y", "n"]) == "y"
    if not upgrade:
        a["main_goal"] = ask("Your main goal right now (one sentence)",
                             load_data("profiles", a["profile"])["default_goal"])
        a["review_day"] = ask("Weekly review day", "friday", WEEKDAYS)
        print("\nFOMO guard: past this many active commitments, saying yes to something new means")
        print("choosing what to pause or drop first.")
        a["max_active_commitments"] = int(ask("Maximum active commitments", "5",
                                              [str(n) for n in range(1, 21)]))
        print("\nYour notes are personal. By default they are kept out of git (.gitignore).")
        a["personal_data_in_git"] = ask("Version your notes in a PRIVATE git repo? (y/n)", "n", ["y", "n"]) == "y"
        a["note_language"] = ask("Note language", "en", available_locales())
    return a


# ------------------------------------------------------------------ main
def print_report(w: Writer, warnings: list[str], lanes: list[str], target: Path,
                 personal_in_git: bool = False) -> None:
    verb = "Would create" if w.dry_run else "Created"
    print(f"\n{verb} {len(w.created)} files, updated {len(w.updated)}, "
          f"skipped {len(w.skipped)} existing (never overwritten).")
    if w.dry_run:
        for rel in w.created:
            print(f"  + {rel}")
    if w.updated:
        for rel in w.updated:
            print(f"  ~ {rel}")
    for msg in warnings + w.warnings:
        print(f"warning: {msg}")
    if len(lanes) > MAX_DEFAULT_LANES:
        print(f"warning: {len(lanes)} lanes. More than {MAX_DEFAULT_LANES} is hard to keep up with each week.")
    if not w.dry_run:
        if personal_in_git:
            print("\nPRIVACY: you chose to version your notes in git. Push only to a PRIVATE repository.")
        else:
            print("\nPRIVACY: your notes, logs and inboxes are listed in .gitignore and stay on this computer.")
        print(f"\nLanes: {', '.join(lanes)}")
        print(f"Next: open Claude Code in {target} and say 'status'.")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate your personal-os workspace.")
    ap.add_argument("--answers", type=Path, help="answers file (.yaml or .json)")
    ap.add_argument("--target", type=Path, help="workspace folder (default: this repo)")
    ap.add_argument("--dry-run", action="store_true", help="show what would be written; write nothing")
    ap.add_argument("--demo", action="store_true", help="fictional sample workspace (default ./demo-workspace)")
    ap.add_argument("--upgrade", action="store_true", help="Lite -> Full, or add lanes/tracks; never loses data")
    ap.add_argument("--enable-connector", action="append", default=[], metavar="ID",
                    help="turn a connector on (Full mode; used by /connectors); repeatable")
    ap.add_argument("--disable-connector", action="append", default=[], metavar="ID",
                    help="turn a connector off (nothing is deleted); repeatable")
    ap.add_argument("--add-lane", action="append", default=[], metavar="LANE",
                    help="add a lane to an existing workspace (used by /add-lane); repeatable")
    ap.add_argument("--today", help=argparse.SUPPRESS)  # YYYY-MM-DD, for tests and demos
    args = ap.parse_args(argv)
    _common.safe_stdout()

    try:
        today = _common.today(args.today)
        seed = None
        if args.demo:
            target = args.target or (TEMPLATE_ROOT / "demo-workspace")
            raw = load_answers_file(TEMPLATE_ROOT / "examples" / "demo" / "answers.yaml")
            raw["demo"] = True
            seed = _yaml.load_file(TEMPLATE_ROOT / "examples" / "demo" / "seed.yaml")
        else:
            target = args.target or TEMPLATE_ROOT
            raw = None
        target = target.resolve()
        existing = _common.load_config(target) if target.exists() else {}
        previous = None

        if raw is None and (args.enable_connector or args.disable_connector):
            if not existing:
                raise SetupError("connectors need an existing workspace (personal-os.yaml); run setup first")
            if existing.get("mode") != "full":
                raise SetupError("connectors are a Full-mode feature: run `python setup.py --upgrade` first")
            current = list(existing.get("connectors") or [])
            for cid in args.enable_connector:
                load_data("connectors", cid)
                if cid in current:
                    print(f"Connector '{cid}' is already on.")
                else:
                    current.append(cid)
                    print(f"Turning on connector '{cid}' (read-only by default; drafts only; "
                          "nothing is sent without your 'send').")
            for cid in args.disable_connector:
                if cid in current:
                    current.remove(cid)
                    print(f"Turning off connector '{cid}'. Its fallback is used from now on.")
                else:
                    print(f"Connector '{cid}' was not on.")
            raw = {**existing, "connectors": current}
            previous = existing
        if raw is None and args.add_lane:
            if not existing:
                raise SetupError("--add-lane needs an existing workspace (personal-os.yaml)")
            for lane in args.add_lane:
                lt = load_data("lane_types", lane)
                if lane in lanes_for(normalize(existing)[0]):
                    raise SetupError(f"lane '{lane}' is already in this workspace")
                key = "shared_lanes" if lt.get("shared") and existing.get("mode") == "full" else "extra_lanes"
                print(f"Adding lane '{lane}' ({lt['name']}) to {key}.")
            add = {"shared_lanes": [l for l in args.add_lane if load_data("lane_types", l).get("shared")
                                    and existing.get("mode") == "full"]}
            add["extra_lanes"] = [l for l in args.add_lane if l not in add["shared_lanes"]]
            raw, _ = merge_for_upgrade(existing, add)
            previous = existing
        if raw is None:
            if args.answers:
                raw = load_answers_file(args.answers)
                if existing:
                    if not args.upgrade:
                        print("personal-os.yaml already exists; treating --answers as an upgrade (additions only).")
                    raw, notes = merge_for_upgrade(existing, raw)
                    for n in notes:
                        print(f"note: {n}")
                    previous = existing
            elif existing:
                if args.upgrade:
                    raw, notes = merge_for_upgrade(existing, interactive(existing, upgrade=True))
                    previous = existing
                else:
                    print("Found personal-os.yaml: re-running with your saved answers (missing files only).")
                    raw = existing
            else:
                if args.upgrade:
                    raise SetupError("nothing to upgrade: no personal-os.yaml in the target folder")
                raw = interactive()

        answers, warnings = normalize(raw)
        if previous is not None:
            previous, _ = normalize(previous)
        w = generate(answers, target, dry_run=args.dry_run, today=today, demo_seed=seed, previous=previous)
        print_report(w, warnings, lanes_for(answers), target, answers["personal_data_in_git"])
        return 0
    except (SetupError, _yaml.YAMLError, _render.RenderError) as exc:
        print(f"setup error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\ncancelled; nothing else was written.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
