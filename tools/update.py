#!/usr/bin/env python3
"""Update an existing workspace to this (newer) copy of the template, without losing edits.

Run it from a fresh, full clone of the template, pointing at your workspace:

    git clone https://github.com/HozaifaMoustafa/personal-os personal-os-new
    python personal-os-new/tools/update.py --target path/to/my-workspace           # plan only (default)
    python personal-os-new/tools/update.py --target path/to/my-workspace --apply   # do it

What happens to each kind of file:
- Your notes (lane trackers, track checklists, inboxes, triage/, people, plans, logs, HANDOFF.md): never touched.
- Template files (tools, skills, tracks, templates ...): replaced only if yours is identical to a
  version the template once shipped. That is checked against this clone's git history, so use a full
  clone, not a zip or `--depth 1`. Files you edited or added are kept.
- Generated instructions (CLAUDE.md, PROTOCOL.md, models.md, agents, README files): replaced if you
  never edited them; otherwise your edits and the template's changes are merged when they do not
  overlap. If they overlap, yours is kept.
- Whenever yours is kept over a newer version, the new version is saved next to the backup so you
  can compare. `--take-new PATH` (or `--take-new all`) uses the new version instead.

Before anything is written, the updated workspace is generated in a temporary folder. If that fails,
nothing changes. Every replaced file is backed up in .personal-os/history/update-<time>/files/, and
nothing is deleted. No network calls.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SOURCE / "tools"))
sys.path.insert(0, str(SOURCE))

import _common  # noqa: E402
import setup as setup_mod  # noqa: E402

# Repository files: only for a workspace that is itself a clone of the template, and only those it still has.
REPO_ITEMS = ["tests", "examples", ".github", "README.md", "LICENSE",
              "CONTRIBUTING.md", "requirements-dev.txt", ".pre-commit-config.yaml"]
# Generated files that hold instructions, not notes. Everything else generated is the user's.
GENERATED = re.compile(
    r"^(CLAUDE\.md|PROTOCOL\.md|models\.md|plans/README\.md|_to_delete/README\.md"
    r"|\.claude/agents/[^/]+\.md|lanes/[^/]+/README\.md|people/_TEMPLATES/.+)$")
IGNORE_FILE = ".gitignore"


class UpdateError(Exception):
    """A problem the user can act on, shown without a traceback."""


@dataclass
class Plan:
    target: Path
    old_version: str
    new_version: str
    writes: dict[str, bytes] = field(default_factory=dict)  # everything that will be written
    added: list[str] = field(default_factory=list)
    replaced: list[str] = field(default_factory=list)
    merged: list[str] = field(default_factory=list)
    kept: dict[str, bytes] = field(default_factory=dict)  # path -> the new version that was not used
    retired: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def _read(path: Path) -> bytes:
    return _lf(path.read_bytes())


def _blob_id(data: bytes) -> str:
    """The id git gives this content."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _files(root: Path, items: list[str]) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for item in items:
        base = root / item
        found = [base] if base.is_file() else sorted(base.rglob("*")) if base.is_dir() else []
        for f in found:
            if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                out[f.relative_to(root).as_posix()] = f
    return out


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text))


def shipped_ids(source: Path) -> tuple[set[str], str | None]:
    """Ids of every file version in the template's git history, and a warning if it is incomplete."""
    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(source), *args], check=True, capture_output=True,
                              encoding="utf-8", errors="replace").stdout

    hint = ("Template files that differ from the new version are therefore kept as if you had edited them. "
            "Use a full `git clone` of the template to avoid this.")
    try:
        if Path(git("rev-parse", "--show-toplevel").strip()).resolve() != source:
            return set(), f"this copy of the template has no git history. {hint}"
        ids = {line.split(" ", 1)[0] for line in git("rev-list", "--objects", "--all").splitlines()}
        shallow = git("rev-parse", "--is-shallow-repository").strip() == "true"
    except (OSError, subprocess.CalledProcessError):
        return set(), f"git or the template's git history is not available. {hint}"
    return ids, f"this clone of the template is shallow. {hint}" if shallow else None


def _render_workspace(code: Path, answers: Path, out: Path, today: str) -> str | None:
    """Generate a workspace with the setup.py in `code`. Returns an error message, or None."""
    r = _run_setup(code, "--answers", str(answers), "--target", str(out), "--today", today)
    return None if r.returncode == 0 else (r.stderr or r.stdout).strip()


def _run_setup(code: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}
    return subprocess.run([sys.executable, str(code / "setup.py"), *args], capture_output=True,
                          encoding="utf-8", errors="replace", env=env, stdin=subprocess.DEVNULL, cwd=str(code))


def _merge(mine: bytes, base: bytes, new: bytes, tmp: Path) -> bytes | None:
    """Three-way merge. None when the changes overlap or git is not installed."""
    paths = []
    for name, data in (("mine", mine), ("base", base), ("new", new)):
        path = tmp / f"merge-{name}"
        path.write_bytes(data)
        paths.append(str(path))
    try:
        r = subprocess.run(["git", "merge-file", "-p", *paths], capture_output=True)
    except OSError:
        return None
    return r.stdout if r.returncode == 0 else None


def _split_ignore(data: bytes) -> tuple[bytes, bytes]:
    """.gitignore = template part + setup.py's managed block and whatever follows it."""
    i = data.find(setup_mod.GITIGNORE_START.encode())
    if i < 0:
        return data, b""
    return data[:i].rstrip(b"\n") + b"\n", data[i:]


def build_plan(target: Path, tmp: Path, take_new: set[str] = frozenset()) -> Plan:
    cfg_path = target / _common.CONFIG_NAME
    cfg = _common.load_config(target)
    if not cfg:
        raise UpdateError(f"no {_common.CONFIG_NAME} in {target}: not a personal-os workspace")
    if target == SOURCE:
        raise UpdateError("this is the workspace's own copy of the tool. Clone the new template into another "
                          "folder and run its tools/update.py with --target pointing here")
    if not (target / "setup.py").is_file():
        raise UpdateError(f"no setup.py in {target}; the workspace is incomplete")
    old, new = str(cfg.get("template_version", "0.0.0")), setup_mod.template_version()
    if _version(new) < _version(old):
        raise UpdateError(f"the workspace uses version {old}, newer than this template ({new})")
    plan = Plan(target, old, new)

    # 1. template files
    ids, warning = shipped_ids(SOURCE)
    if warning:
        plan.notes.append(warning)
    in_place = [i for i in REPO_ITEMS if (target / i).exists() or i == "CONTRIBUTING.md"] if (target / "tests").is_dir() else []
    items = list(setup_mod.RUNTIME_ITEMS) + in_place
    shipped, present = _files(SOURCE, items), _files(target, items)
    for rel, src in shipped.items():
        fresh, tail = _read(src), b""
        if rel == IGNORE_FILE:
            fresh = _split_ignore(fresh)[0]
        if rel not in present:
            plan.writes[rel] = fresh
            plan.added.append(rel)
            continue
        mine = _read(present[rel])
        if rel == IGNORE_FILE:
            mine, tail = _split_ignore(mine)
        if mine == fresh:
            continue
        if _blob_id(mine) in ids or _wanted(rel, take_new):
            plan.writes[rel] = fresh + (b"\n" + tail if tail else b"")
            plan.replaced.append(rel)
        else:
            plan.kept[rel] = fresh
    plan.retired = [rel for rel, f in present.items() if rel not in shipped and _blob_id(_read(f)) in ids]

    # 2. generated instructions: old template output vs yours vs new template output
    stage, base_dir, new_dir = tmp / "stage", tmp / "base", tmp / "new"
    for rel, f in _files(target, list(setup_mod.RUNTIME_ITEMS)).items():
        _put(stage, rel, _read(f))
    for rel, data in plan.writes.items():
        _put(stage, rel, data)
    today = str(cfg.get("created") or dt.date.today().isoformat())
    error = _render_workspace(stage, cfg_path, new_dir, today)
    if error:
        kept = "".join(f"\n  you edited: {rel}" for rel in plan.kept)
        raise UpdateError("the new version does not work with this workspace, so nothing was changed:\n"
                          f"{error}{kept}\nFix the file named above, or use --take-new PATH for a file you edited.")
    base_error = _render_workspace(target, cfg_path, base_dir, today)
    if base_error:
        plan.notes.append("the workspace's own setup.py did not run, so edited instructions cannot be merged: "
                          + base_error.splitlines()[-1])
    for f in sorted(p for p in new_dir.rglob("*") if p.is_file()):
        rel = f.relative_to(new_dir).as_posix()
        yours = target / rel
        if not GENERATED.match(rel) or not yours.is_file():
            continue  # missing files are created by setup.py at the end
        fresh, mine = _read(f), _read(yours)
        base = _read(base_dir / rel) if (base_dir / rel).is_file() else None
        if mine == fresh or base == fresh:
            continue
        if mine == base or _wanted(rel, take_new):
            plan.writes[rel] = fresh
            plan.replaced.append(rel)
            continue
        merged = _merge(mine, base, fresh, tmp) if base is not None else None
        if merged is None:
            plan.kept[rel] = fresh
        elif merged != mine:
            plan.writes[rel] = merged
            plan.merged.append(rel)

    unknown = take_new - {"all"} - set(plan.writes) - set(plan.kept)
    if unknown:
        plan.notes.append("--take-new had nothing to do for: " + ", ".join(sorted(unknown)))
    return plan


def _wanted(rel: str, take_new: set[str]) -> bool:
    return "all" in take_new or rel in take_new


def _put(root: Path, rel: str, data: bytes) -> None:
    p = root.joinpath(*rel.split("/"))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def format_plan(plan: Plan) -> str:
    out = [f"Update {plan.target}", f"Template version: {plan.old_version} -> {plan.new_version}", ""]
    for title, mark, rels in (
            ("New files", "+", plan.added),
            ("Replace (you never edited these)", "~", plan.replaced),
            ("Merge (your edits and the new text do not overlap)", "&", plan.merged),
            ("Keep yours (you edited these; the template's version is saved to compare)", "=", list(plan.kept)),
            ("No longer part of the template (left in place)", "?", plan.retired)):
        if rels:
            out += [f"{title}: {len(rels)}", *(f"  {mark} {rel}" for rel in rels), ""]
    if not plan.writes and not plan.kept:
        out += ["Already up to date.", ""]
    out += [f"note: {n}" for n in plan.notes]
    out.append("Your notes, inboxes, logs, triage/ and people are not touched.")
    return "\n".join(out)


def apply_plan(plan: Plan, today: dt.date) -> Path | None:
    """Write the plan. Returns the backup folder. On any error the old files are put back."""
    target = plan.target
    if not plan.writes and plan.old_version == plan.new_version:
        return None  # files kept as edited are not news on a second run
    store = target / ".personal-os" / "history" / f"update-{dt.datetime.now():%Y%m%d-%H%M%S-%f}"
    store.mkdir(parents=True)
    existing = [rel for rel in plan.writes if (target / rel).is_file()]
    # setup.py refreshes these at the end, so they are backed up as well
    touched = [_common.CONFIG_NAME, "CLAUDE.md", "Decision_Log.md", IGNORE_FILE,
               ".claude/settings.json", ".claude/settings.local.json"]
    saved = list(dict.fromkeys(existing + [r for r in touched if (target / r).is_file()]))
    for rel in saved:
        dest = store / "files" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(target / rel, dest)
    for rel, data in plan.kept.items():
        _put(store / "new", rel, data)
    try:
        for rel, data in plan.writes.items():
            _put(target, rel, data)
        r = _run_setup(target, "--today", today.isoformat())
        if r.returncode != 0:
            raise UpdateError(f"setup.py failed after the update: {(r.stderr or r.stdout).strip()}")
        if (target / "Decision_Log.md").is_file():
            setup_mod.append_decision(
                setup_mod.Writer(target, False), today,
                f"Template updated: {plan.old_version} → {plan.new_version}",
                f"{len(plan.added)} new, {len(plan.replaced)} replaced, {len(plan.merged)} merged, "
                f"{len(plan.kept)} kept as edited. Backup: {store.relative_to(target).as_posix()}/.",
                "Requested with tools/update.py. Notes, inboxes and logs were not changed.",
                str(_common.load_config(target).get("name", "Me")))
    except BaseException:
        for rel in saved:
            shutil.copyfile(store / "files" / rel, target / rel)
        for rel in plan.writes:
            if rel not in existing:
                (target / rel).unlink(missing_ok=True)  # created by this run a moment ago
        raise
    return store


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--target", type=Path, required=True, help="your workspace (the folder with personal-os.yaml)")
    ap.add_argument("--apply", action="store_true", help="do it (default: show the plan only)")
    ap.add_argument("--take-new", action="append", default=[], metavar="PATH",
                    help="use the new version of a file you edited ('all' for every one); yours is backed up")
    ap.add_argument("--today", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    _common.safe_stdout()
    try:
        with tempfile.TemporaryDirectory(prefix="personal-os-update-") as tmp:
            plan = build_plan(args.target.resolve(), Path(tmp).resolve(),
                              {p.replace("\\", "/") for p in args.take_new})
        print(format_plan(plan))
        if not args.apply:
            print("\nNothing was changed. Add --apply to do it.")
            return 0
        store = apply_plan(plan, _common.today(args.today))
        if store is None:
            print("\nNothing to do." + (" To use the new version of a file you edited: --take-new PATH."
                                         if plan.kept else ""))
            return 0
        print(f"\nDone. Backup of every changed file: {store / 'files'}")
        if plan.kept:
            print(f"The template's versions of the files you edited: {store / 'new'}")
        return 0
    except (UpdateError, setup_mod.SetupError, _common._yaml.YAMLError, OSError) as exc:
        print(f"update error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
