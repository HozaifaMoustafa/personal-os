#!/usr/bin/env python3
"""Write guard for personal-os lane agents (a Claude Code PreToolUse hook).

Wired up by setup.py in .claude/settings.json for Edit|Write|MultiEdit|NotebookEdit.
Claude Code passes the tool call as JSON on stdin. Inside a subagent the input
carries `agent_type` (the agent's `name`), per https://code.claude.com/docs/en/hooks
("Common input fields").

Rule: if the agent is a lane agent (a folder lanes/<agent_type>/ exists), it may
write only inside lanes/<agent_type>/. Anything else is blocked with exit code 2
and a reason on stderr. HQ (no agent_type) and non-lane agents are not
restricted by this hook.

If the hook input cannot be read, the edit is BLOCKED with a message (fail
closed). setup.py registers the hook with `"onFailure": "block"`, so a missing
interpreter also blocks instead of silently letting edits through.

Turn it off (one line): set `write_guard: off` in personal-os.yaml.
(Or start Claude Code with --settings '{"disableAllHooks": true}' for one run,
which disables every hook, not only this one.)

This is a guard, not a sandbox: it covers the file-editing tools only. Lane
agents get no Bash tool, so they cannot edit files another way.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _yaml  # noqa: E402

FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def decide(event: dict, project_dir: Path) -> tuple[bool, str]:
    """Return (allowed, reason)."""
    agent = event.get("agent_type") or ""
    if event.get("tool_name") not in FILE_TOOLS or not agent:
        return True, ""
    lanes_dir = project_dir / "lanes"
    if not (lanes_dir / agent).is_dir():
        return True, ""
    tool_input = event.get("tool_input") or {}
    raw = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not raw:
        return False, f"personal-os guard: {agent} lane agent sent a file edit with no path."
    target = Path(raw)
    if not target.is_absolute():
        target = Path(event.get("cwd") or project_dir) / target
    allowed_root = (lanes_dir / agent).resolve()
    try:
        target.resolve().relative_to(allowed_root)
        return True, ""
    except ValueError:
        return False, (
            f"personal-os guard: the {agent} lane agent may write only inside lanes/{agent}/. "
            f"Blocked: {raw}. Put the change in your report under 'Handoffs for HQ' instead."
        )


UNREADABLE = (
    "personal-os guard: could not read the hook input, so this edit was blocked to be safe. "
    "If this keeps happening, set `write_guard: off` in personal-os.yaml and report a bug."
)


def guard_enabled(project_dir: Path) -> bool:
    cfg = project_dir / "personal-os.yaml"
    try:
        data = _yaml.load_file(cfg) if cfg.exists() else {}
    except (OSError, ValueError):
        return True  # an unreadable config never switches the guard off
    value = data.get("write_guard", "on") if isinstance(data, dict) else "on"
    return str(value).lower() not in ("off", "false", "no")


def main() -> int:
    try:
        event = json.loads(sys.stdin.read())
        if not isinstance(event, dict):
            raise ValueError("hook input is not a JSON object")
    except (ValueError, UnicodeDecodeError):
        print(UNREADABLE, file=sys.stderr)
        return 2
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or ".").resolve()
    if not guard_enabled(project):
        return 0
    allowed, reason = decide(event, project)
    if not allowed:
        print(reason, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
