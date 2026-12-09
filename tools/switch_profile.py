#!/usr/bin/env python3
"""Switch a personal-os workspace to another profile (e.g. student -> graduate).

    python tools/switch_profile.py --to graduate            # show the plan only (default)
    python tools/switch_profile.py --to graduate --apply    # do it
    python tools/switch_profile.py --to graduate --focus research --apply

What --apply does, and nothing else:
1. Creates the new profile's lanes (setup.py rules: existing files are never overwritten).
2. For every lane the new profile does not have, moves its open inbox lines into the
   target lane's inbox, and its archive lines into the target lane's archive (same month).
   Targets come from `migrate_from` in profiles/<new>.yaml (first lane that exists wins).
3. Moves the old lane's folder to `lanes/_archived/<lane>/` (gitignored), with its emptied inbox
   folder in `_inbox/` and its agent file as `_agent.md`, and adds a "Review ..." inbox line.
   Nothing is deleted. `_to_delete/` stays reserved for files someone thinks are unwanted.
4. Shared lanes stay. If a shared lane's view changes (e.g. Opportunities: internships ->
   full-time), files of the old view move to `lanes/_archived/<lane>/`, with a review line for
   the lane that now owns those records, so there is still exactly one application tracker.
5. Updates personal-os.yaml and CLAUDE.md's lanes table, and logs a Decision Log entry.
Every inbox line that existed before exists afterwards, in an active inbox or archive.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS.parent))

import _common  # noqa: E402
import inbox_status  # noqa: E402
import setup as setup_mod  # noqa: E402

MOVED_MARK = "<!-- moved from {src} on {date} by /switch-profile -->"


class SwitchError(Exception):
    pass


def _items(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [l for l in _common.read_text(path).splitlines()
            if _common.looks_like_item(l) and _common.parse_inbox_line(l)]


def build_plan(root: Path, to_profile: str, focus: str | None = None) -> dict:
    cfg = _common.load_config(root)
    if not cfg:
        raise SwitchError("no personal-os.yaml here; run setup.py first")
    src = cfg.get("profile", "student")
    if src == to_profile:
        raise SwitchError(f"this workspace already uses the '{to_profile}' profile")
    old, _ = setup_mod.normalize(cfg)
    new_profile = setup_mod.load_data("profiles", to_profile)
    raw = {k: v for k, v in cfg.items() if k not in ("focus", "main_goal")}
    raw["profile"] = to_profile
    if focus:
        raw["focus"] = focus
    if cfg.get("main_goal") and cfg.get("main_goal") != setup_mod.load_data("profiles", src)["default_goal"]:
        raw["main_goal"] = cfg["main_goal"]  # keep a goal the user wrote; replace the old default
    new, _ = setup_mod.normalize(raw)
    old_lanes, new_lanes = setup_mod.lanes_for(old), setup_mod.lanes_for(new)
    rules = (new_profile.get("migrate_from") or {}).get(src, {})
    moves = []
    for lane in old_lanes:
        if lane in new_lanes:
            continue
        candidates = [c for c in rules.get(lane, []) if c in new_lanes]
        target = candidates[0] if candidates else ("admin" if "admin" in new_lanes else new_lanes[0])
        inbox = root / "inboxes" / lane / "inbox.md"
        archives = sorted((root / "inboxes" / lane / "archive").glob("*.md"))
        moves.append({
            "lane": lane, "target": target, "rule": bool(candidates),
            "open_lines": _items(inbox),
            "archive_lines": {a.name: _items(a) for a in archives},
            "lane_files": sorted(p.relative_to(root).as_posix() for p in (root / "lanes" / lane).rglob("*")
                                 if p.is_file()),
        })
    view_changes = []
    old_views = setup_mod.load_data("profiles", src).get("shared_lane_views") or {}
    new_views = new_profile.get("shared_lane_views") or {}
    for lane in new_lanes:
        if lane in old_lanes and old_views.get(lane) != new_views.get(lane):
            ld = setup_mod.load_data("lane_types", lane)
            old_view = (ld.get("views") or {}).get(old_views.get(lane)) or {}
            new_view = (ld.get("views") or {}).get(new_views.get(lane)) or {}
            stale = [f for f in old_view.get("files", []) if f not in new_view.get("files", [])]
            existing = [f"lanes/{lane}/{Path(f).name}" for f in stale if (root / "lanes" / lane / Path(f).name).exists()]
            owner = None
            if "applications" in (old_view.get("owns") or []):
                owners = validate_owner(new, new_lanes)
                owner = owners[0] if owners else lane
            view_changes.append({"lane": lane, "from": old_views.get(lane), "to": new_views.get(lane),
                                 "files": existing, "review_lane": owner or lane})
    return {"root": root, "from": src, "to": to_profile, "old": old, "new": new,
            "old_lanes": old_lanes, "new_lanes": new_lanes, "moves": moves, "view_changes": view_changes}


def validate_owner(answers: dict, lanes: list[str]) -> list[str]:
    views = setup_mod.load_data("profiles", answers["profile"]).get("shared_lane_views") or {}
    return setup_mod.validate_data.Validator(setup_mod.TEMPLATE_ROOT).owners(lanes, views, "applications")


def format_plan(plan: dict) -> str:
    out = [f"Switch profile: {plan['from']} -> {plan['to']}",
           f"Lanes now:   {', '.join(plan['old_lanes'])}",
           f"Lanes after: {', '.join(plan['new_lanes'])}", ""]
    for m in plan["moves"]:
        n_arch = sum(len(v) for v in m["archive_lines"].values())
        how = "migrate_from rule" if m["rule"] else "no rule, fallback"
        out.append(f"- {m['lane']} -> {m['target']} ({how}): {len(m['open_lines'])} open line(s), "
                   f"{n_arch} archived line(s); {len(m['lane_files'])} lane file(s) and the agent file "
                   f"move to lanes/_archived/{m['lane']}/")
    for v in plan["view_changes"]:
        out.append(f"- {v['lane']}: view {v['from']} -> {v['to']}; "
                   + (f"{', '.join(v['files'])} move to lanes/_archived/{v['lane']}/ (review line for {v['review_lane']})"
                      if v["files"] else "no files to move"))
    if not plan["moves"] and not plan["view_changes"]:
        out.append("- no lanes to migrate")
    out += ["", "Nothing is deleted. Run again with --apply to do this."]
    return "\n".join(out)


ARCHIVED = "lanes/_archived"


def _move(root: Path, rel: str, dest_rel: str) -> str | None:
    """Move a file or folder inside the workspace (a rename, never a delete)."""
    src = root / rel
    if not src.exists():
        return None
    dest = root / dest_rel
    if dest.exists():
        dest = dest.with_name(f"{dest.name}-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    src.rename(dest)
    return dest.relative_to(root).as_posix()


def _append_lines(path: Path, lines: list[str], mark: str, header: str = "") -> None:
    if not lines:
        return
    prefix = "" if path.exists() else header
    text = _common.read_text(path) if path.exists() else ""
    sep = "" if not text or text.endswith("\n") else "\n"
    _common.append_text(path, prefix + sep + mark + "\n" + "\n".join(lines) + "\n")


def apply_plan(plan: dict, today: dt.date) -> list[str]:
    root: Path = plan["root"]
    done: list[str] = []
    w = setup_mod.generate(plan["new"], root, today=today)
    done.append(f"created {len(w.created)} file(s) for the new lanes")
    d = today.isoformat()
    for m in plan["moves"]:
        target_inbox = root / "inboxes" / m["target"] / "inbox.md"
        mark = MOVED_MARK.format(src=m["lane"], date=d)
        _append_lines(target_inbox, m["open_lines"], mark)
        for month, lines in m["archive_lines"].items():
            arch = root / "inboxes" / m["target"] / "archive" / month
            _append_lines(arch, lines, mark, inbox_status.archive_header(root, m["target"], Path(month).stem))
        arch = f"{ARCHIVED}/{m['lane']}"
        moved = [x for x in (_move(root, f"lanes/{m['lane']}", arch),
                             _move(root, f"inboxes/{m['lane']}", f"{arch}/_inbox"),
                             _move(root, f".claude/agents/{m['lane']}.md", f"{arch}/_agent.md")) if x]
        if m["lane_files"]:
            _common.append_text(target_inbox, _common.inbox_line(
                today, "hq", f"Review {len(m['lane_files'])} file(s) from the old {m['lane']} lane in "
                             f"{arch}/ and copy anything you still use into a lane") + "\n")
        done.append(f"{m['lane']} -> {m['target']}: moved {len(m['open_lines'])} open line(s); "
                    f"archived: {', '.join(moved)}")
    for v in plan["view_changes"]:
        moved = [x for x in (_move(root, f, f"{ARCHIVED}/{v['lane']}/{Path(f).name}") for f in v["files"]) if x]
        if moved:
            _common.append_text(root / "inboxes" / v["review_lane"] / "inbox.md", _common.inbox_line(
                today, "hq", f"Review {', '.join(moved)} (old {v['from']} view) and copy any open "
                             f"records into this lane") + "\n")
            done.append(f"{v['lane']}: view {v['from']} -> {v['to']}; archived: {', '.join(moved)}")
    detail = "; ".join(f"{m['lane']} -> {m['target']}" for m in plan["moves"]) or "no lanes migrated"
    setup_mod.append_decision(
        setup_mod.Writer(root, False), today, f"Profile switched: {plan['from']} → {plan['to']}",
        f"Lanes now: {', '.join(plan['new_lanes'])}. Migrated: {detail}.",
        "Requested with /switch-profile. Open inbox lines and archives were moved; old lane files went to "
        "lanes/_archived/ for review. Nothing was deleted.", plan["new"]["name"])
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--to", required=True, help="profile id, e.g. graduate")
    ap.add_argument("--focus", help="focus option for the new profile, if it has one")
    ap.add_argument("--apply", action="store_true", help="do it (default: show the plan only)")
    ap.add_argument("--root", type=Path, default=TOOLS.parent)
    ap.add_argument("--today", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    _common.safe_stdout()
    try:
        plan = build_plan(args.root.resolve(), args.to, args.focus)
        print(format_plan(plan))
        if args.apply:
            print("\nApplying...")
            for line in apply_plan(plan, _common.today(args.today)):
                print(f"  {line}")
        return 0
    except (SwitchError, setup_mod.SetupError) as exc:
        print(f"switch-profile error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
