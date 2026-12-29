"""Pairing for the web UI's optional phone access (standard library only).

The server never listens beyond this computer. A private proxy such as `tailscale serve`
runs on this computer and forwards the phone's requests, so a request counts as "from a
phone" when it carries a proxy header or names a host other than this computer. Those
requests get nothing personal until the phone is paired:

- A pairing code is shown only on this computer. It works once, for 10 minutes, and stops
  working after 5 wrong tries.
- The paired phone gets a random key in an HttpOnly, Secure cookie. Only the key's SHA-256
  is stored, in .personal-os/phones.json (never committed).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import re
import secrets
import time
from pathlib import Path

try:
    from . import _common  # type: ignore
except ImportError:  # pragma: no cover
    import _common  # type: ignore

STORE = ".personal-os/phones.json"
COOKIE = "personal_os_phone"
CODE_SECONDS = 10 * 60
MAX_TRIES = 5
KEEP_DAYS = 90
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L: the code is typed by hand
HOST_RE = re.compile(r"(?=.{4,253}$)[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")


def clean_host(value: str) -> str:
    """'https://My-PC.tail1234.ts.net/' -> 'my-pc.tail1234.ts.net'. Raises ValueError for anything else."""
    host = value.strip().lower()
    if host.startswith("https://"):
        host = host[len("https://"):]
    host = host.rstrip("/").rstrip(".")
    if not HOST_RE.fullmatch(host) or host.replace(".", "").isdigit():
        raise ValueError("use the private name of this computer, for example my-pc.tail1234.ts.net")
    return host


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class Pairing:
    def __init__(self, root: Path, clock=time.monotonic):
        self.path = root / STORE
        self.clock = clock
        self._code = ""
        self._until = 0.0
        self._tries = 0

    # -- codes
    def new_code(self) -> str:
        """A fresh code. Any earlier unused code stops working."""
        self._code = "".join(secrets.choice(ALPHABET) for _ in range(8))
        self._until = self.clock() + CODE_SECONDS
        self._tries = 0
        return f"{self._code[:4]}-{self._code[4:]}"

    def redeem(self, given: str, today: dt.date) -> str | None:
        """The phone's new key when the code is right, otherwise None."""
        if not self._code or self.clock() > self._until:
            self._code = ""
            return None
        typed = re.sub(r"[\s-]", "", given).upper()
        if not hmac.compare_digest(typed.encode("utf-8"), self._code.encode("utf-8")):
            self._tries += 1
            if self._tries >= MAX_TRIES:
                self._code = ""
            return None
        self._code = ""
        key = secrets.token_urlsafe(32)
        self._save([*self.phones(today), {"key_sha256": _hash(key), "paired": today.isoformat()}])
        return key

    # -- paired phones
    def phones(self, today: dt.date) -> list[dict]:
        """Phones paired in the last KEEP_DAYS days. An unreadable file means no phones (fail closed)."""
        try:
            data = json.loads(_common.read_text(self.path))
            return [p for p in data["phones"] if isinstance(p["key_sha256"], str)
                    and 0 <= (today - _common.parse_date(p["paired"])).days < KEEP_DAYS]
        except (OSError, ValueError, KeyError, TypeError):
            return []

    def knows(self, key: str, today: dt.date) -> bool:
        if not key:
            return False
        digest = _hash(key)
        return any([hmac.compare_digest(digest.encode(), p["key_sha256"].encode()) for p in self.phones(today)])

    def forget_all(self, today: dt.date) -> int:
        n = len(self.phones(today))
        self._code = ""
        if self.path.exists():
            self._save([])
        return n

    def _save(self, phones: list[dict]) -> None:
        _common.write_text(self.path, json.dumps({"phones": phones}, indent=2) + "\n")
