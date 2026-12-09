#!/usr/bin/env python3
"""Which connectors are on, what each may do, and which path is active (connector or fallback).

    python tools/check_connectors.py                     # summary for this workspace
    python tools/check_connectors.py --all               # also list connectors that are off
    python tools/check_connectors.py --record gmail ok   # HQ records a connection test result
    python tools/check_connectors.py --record gmail failed --note "not listed in /mcp"
    python tools/check_connectors.py --json

This tool makes no network calls and cannot see Claude Code's MCP connections.
"Active path" comes from the last connection test HQ recorded in
.personal-os/connector_status.yaml (gitignored): ok = the connector is used;
failed or never tested = the fallback is used, and HQ says so. Never guess data.
No credentials are read or written.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
import _yaml  # noqa: E402

STATUS_FILE = ".personal-os/connector_status.yaml"


def load_status(root: Path) -> dict:
    path = root / STATUS_FILE
    if not path.exists():
        return {}
    try:
        data = _yaml.load_file(path)
    except (OSError, _yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def record(root: Path, connector: str, result: str, note: str, today: str) -> None:
    if result not in ("ok", "failed"):
        raise ValueError("result must be ok or failed")
    if not (root / "connectors" / f"{connector}.yaml").exists():
        raise ValueError(f"unknown connector '{connector}'")
    data = load_status(root)
    data[connector] = {"result": result, "checked": today, "note": note.replace("\n", " ")[:200]}
    _common.write_text(root / STATUS_FILE,
                       "# Last connection test per connector, recorded by HQ. No credentials here.\n"
                       + _yaml.dumps(data))


def report(root: Path, include_off: bool = False) -> list[dict]:
    cfg = _common.load_config(root)
    enabled = list(cfg.get("connectors") or [])
    status = load_status(root)
    rows = []
    for path in sorted((root / "connectors").glob("*.yaml")):
        c = _yaml.load_file(path)
        on = c["id"] in enabled
        if not on and not include_off:
            continue
        st = status.get(c["id"]) or {}
        result = st.get("result") if on else None
        active = "connector" if result == "ok" else "fallback"
        rows.append({
            "id": c["id"], "name": c["name"], "on": on, "kind": c["kind"],
            "last_test": f"{result} on {st.get('checked')}" + (f" ({st['note']})" if st.get("note") else "")
                         if result else ("never tested" if on else "-"),
            "active_path": active if on else "off",
            "capabilities": c["capabilities"],
            "drafts_only": c["permissions"]["drafts"],
            "needs_send": c["permissions"]["needs_send"],
            "never": c["permissions"]["never"],
            "entry_point": c["entry_point"],
            "fallback": c["fallback"],
            "connection_test": c["connection_test"],
        })
    for missing in [e for e in enabled if not (root / "connectors" / f"{e}.yaml").exists()]:
        rows.append({"id": missing, "name": missing, "on": True, "kind": "?", "last_test": "-",
                     "active_path": "fallback", "capabilities": [], "drafts_only": [], "needs_send": [],
                     "never": [], "entry_point": "capture",
                     "fallback": "Unknown connector id in personal-os.yaml: work manually.", "connection_test": "-"})
    return rows


def format_report(rows: list[dict], cfg_mode: str) -> str:
    if not rows:
        hint = " (Lite mode has none; run `python setup.py --upgrade` for Full)" if cfg_mode == "lite" else ""
        return ("No connectors are on" + hint + ". Everything works without them: paste content in and use "
                "/capture. Turn one on with `python setup.py --enable-connector <id>`.")
    out = []
    for r in rows:
        state = "ON " if r["on"] else "off"
        out.append(f"[{state}] {r['name']} ({r['id']}) · {r['kind']}")
        if not r["on"]:
            continue
        out.append(f"      last test: {r['last_test']}")
        if r["active_path"] == "connector":
            out.append("      active path: CONNECTOR (read-only by default)")
        else:
            out.append(f"      active path: FALLBACK. {r['fallback']}")
            out.append(f"      to test it: {r['connection_test']}")
        out.append("      can: " + "; ".join(r["capabilities"]))
        if r["drafts_only"]:
            out.append("      drafts only: " + "; ".join(r["drafts_only"]))
        out.append("      needs your \"send\": " + "; ".join(r["needs_send"]))
        out.append("      never: " + "; ".join(r["never"]))
        if r["entry_point"] == "capture":
            out.append("      brings things in through: inboxes/_capture/ (then /triage, the cap and the digest limit)")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--all", action="store_true", help="also list connectors that are off")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--record", nargs=2, metavar=("CONNECTOR", "RESULT"), help="record a test result: ok or failed")
    ap.add_argument("--note", default="")
    ap.add_argument("--today", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    _common.safe_stdout()
    root = args.root.resolve()
    if args.record:
        try:
            record(root, args.record[0], args.record[1], args.note, _common.today(args.today).isoformat())
        except ValueError as exc:
            print(f"check-connectors error: {exc}", file=sys.stderr)
            return 2
        print(f"Recorded: {args.record[0]} {args.record[1]}")
    rows = report(root, args.all)
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
    else:
        print(format_report(rows, str(_common.load_config(root).get("mode", "lite"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
