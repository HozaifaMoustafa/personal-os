#!/usr/bin/env python3
"""Block commits that contain secrets, personal contact data, or anything under people/.

    python tools/check_secrets.py FILE [FILE ...]   # what pre-commit runs on staged files
    python tools/check_secrets.py --all             # scan the whole folder (CI does this)

Exit code 1 lists every problem as `path:line: reason`. Finds:
- private keys, cloud and API tokens (GitHub, Google, Slack, AWS, Anthropic, generic "sk-")
- `Authorization: Bearer <real-looking token>` and `api_key = "<long value>"` assignments
- email addresses (allowed: example.com/.org/.net and GitHub or Anthropic no-reply addresses)
- files that must never be committed: people/ (except people/_TEMPLATES/), .env files,
  credentials or token JSON, key files, .personal-os/, .claude/settings.local.json

A line can opt out with the comment `secrets-check: ignore` (use it only for documented
placeholders). This is a safety net, not a guarantee. No network calls.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402

PATTERNS = [
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("Google OAuth token", re.compile(r"\bya29\.[0-9A-Za-z_-]{20,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[0-9A-Za-z-]{10,}")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("API secret key", re.compile(r"\bsk-[A-Za-z0-9]{32,}\b")),
    ("bearer token", re.compile(r"Bearer\s+(?!YOUR_|<|\$\{)[A-Za-z0-9._~+/=-]{20,}")),
    ("hard-coded secret", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|token|password|passwd)\b\s*[:=]\s*['\"](?!YOUR_|<|\$\{)[^'\"\s]{12,}['\"]")),
]
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "users.noreply.github.com", "anthropic.com")
IGNORE_MARK = "secrets-check: ignore"
BLOCKED_NAMES = re.compile(r"^(?:\.env(?:\..*)?|credentials.*\.json|token.*\.json|client_secret.*\.json|.*\.pem|.*\.key)$",
                           re.I)
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".venv", "node_modules", "demo-workspace"}
TEXT_LIMIT = 2_000_000


def blocked_path(rel: str) -> str | None:
    parts = rel.replace("\\", "/").split("/")
    if parts[0] == "people" and not (len(parts) > 1 and parts[1] == "_TEMPLATES"):
        return "people/ is private and never committed (only people/_TEMPLATES/ ships)"
    if parts[0] == ".personal-os":
        return ".personal-os/ holds local state and is never committed"
    if rel.replace("\\", "/") == ".claude/settings.local.json":
        return "machine-specific settings are never committed"
    if BLOCKED_NAMES.match(parts[-1]):
        return "credential or environment file"
    return None


def scan_text(text: str) -> list[tuple[int, str]]:
    problems = []
    for n, line in enumerate(text.splitlines(), start=1):
        if IGNORE_MARK in line:
            continue
        for label, rx in PATTERNS:
            if rx.search(line):
                problems.append((n, label))
        for m in EMAIL_RE.finditer(line):
            domain = m.group(0).split("@", 1)[1].lower()
            if not domain.endswith(ALLOWED_EMAIL_DOMAINS):
                problems.append((n, "email address"))
    return problems


def check_file(path: Path, rel: str) -> list[str]:
    out = []
    reason = blocked_path(rel)
    if reason:
        out.append(f"{rel}: {reason}")
    try:
        data = path.read_bytes()
    except OSError:
        return out
    if len(data) > TEXT_LIMIT or b"\x00" in data[:4096]:
        return out  # binary or huge: not scanned
    text = data.decode("utf-8", errors="replace")
    out += [f"{rel}:{n}: {label}" for n, label in scan_text(text)]
    return out


def iter_all(root: Path):
    for p in sorted(root.rglob("*")):
        if p.is_file() and not (set(p.relative_to(root).parts) & SKIP_DIRS):
            yield p


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--all", action="store_true", help="scan every file under --root")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = ap.parse_args(argv)
    _common.safe_stdout()
    root = args.root.resolve()
    paths = list(iter_all(root)) if args.all else [f if f.is_absolute() else Path.cwd() / f for f in args.files]
    problems = []
    for p in paths:
        try:
            rel = p.resolve().relative_to(root).as_posix()
        except ValueError:
            rel = p.as_posix()
        problems += check_file(p, rel)
    for line in problems:
        print(f"BLOCKED {line}")
    if problems:
        print(f"\n{len(problems)} problem(s). Remove the secret or personal data, or move the file out of the "
              "commit. For a documented placeholder only, add the comment 'secrets-check: ignore' on that line.")
        return 1
    print(f"secrets check: {len(paths)} file(s) clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
