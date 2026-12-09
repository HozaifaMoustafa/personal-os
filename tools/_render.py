"""Minimal ``{{ name }}`` template renderer (standard library only).

* ``{{ key }}`` / ``{{ key.sub }}`` are replaced from a context dict.
* A missing key raises RenderError, so typos in templates fail loudly.
* ``{{! comment }}`` is removed.
No loops or conditionals on purpose: lists are pre-rendered in Python so
templates stay plain Markdown a human can edit.
"""
from __future__ import annotations

import re
from typing import Any

_TAG = re.compile(r"\{\{\s*(!?)\s*([^}]*?)\s*\}\}")


class RenderError(KeyError):
    pass


def lookup(ctx: dict, dotted: str) -> Any:
    value: Any = ctx
    for part in dotted.split("."):
        if isinstance(value, dict) and part in value:
            value = value[part]
        else:
            raise RenderError(f"template variable not found: {dotted}")
    return value


def render(template: str, ctx: dict, name: str = "<template>") -> str:
    def sub(m: re.Match) -> str:
        if m.group(1) == "!":
            return ""
        try:
            value = lookup(ctx, m.group(2))
        except RenderError as exc:
            raise RenderError(f"{name}: {exc.args[0]}") from None
        return "" if value is None else str(value)

    out = _TAG.sub(sub, template)
    # Locale strings may contain tags such as {{ lane.name }}: one more pass resolves them.
    return _TAG.sub(sub, out) if _TAG.search(out) else out
