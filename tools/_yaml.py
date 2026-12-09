"""Tiny YAML-subset parser and dumper (standard library only).

personal-os keeps its data in YAML but must run with no third-party
packages, so this module supports a small, documented subset:

* block mappings      ``key: value`` and nested ``key:`` + indented block
* block sequences     ``- item``, including ``- key: value`` mapping items
* flow sequences      ``[a, "b c", 3]`` (scalars only, no nesting)
* empty collections   ``[]`` and ``{}``
* scalars             plain strings, "double" (JSON escapes), 'single',
                      integers, floats, true/false, null/~
* block strings       ``|``, ``|-``, ``>``, ``>-``
* comments            ``# ...`` at line start or after whitespace

Not supported (raises YAMLError): anchors/aliases, tags, flow mappings with
content, multi-document streams, tabs in indentation, complex keys.
Dates stay strings. See CONTRIBUTING.md, "YAML subset".
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

__all__ = ["YAMLError", "loads", "load_file", "dumps"]


class YAMLError(ValueError):
    """Raised for input outside the supported subset or malformed input."""


_INT_RE = re.compile(r"^[-+]?\d+$")
_FLOAT_RE = re.compile(r"^[-+]?(\d+\.\d*|\.\d+)([eE][-+]?\d+)?$")
_KEY_RE = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_ .\-/]*?|\"[^\"]*\"|'[^']*')\s*:(\s|$)")
_BLOCK_STYLES = ("|", "|-", ">", ">-")


def _strip_comment(text: str) -> str:
    """Remove a trailing comment that is outside quotes."""
    quote = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            if i == 0 or text[i - 1] in " [,:-":
                quote = ch
        elif ch == "#" and (i == 0 or text[i - 1] in " \t"):
            return text[:i].rstrip()
        i += 1
    return text.rstrip()


class _Line:
    __slots__ = ("indent", "text", "no")

    def __init__(self, indent: int, text: str, no: int):
        self.indent = indent
        self.text = text
        self.no = no


class _Parser:
    def __init__(self, source: str, name: str = "<string>"):
        self.name = name
        if source.startswith("﻿"):
            source = source[1:]
        self.raw_lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        self.lines: list[_Line | None] = []
        for no, raw in enumerate(self.raw_lines, start=1):
            stripped = raw.lstrip(" ")
            if stripped.startswith("\t"):
                self.lines.append(_Line(-1, stripped, no))
                continue
            text = _strip_comment(stripped)
            self.lines.append(_Line(len(raw) - len(stripped), text, no) if text else None)
        self.i = 0

    def error(self, msg: str, line: _Line | None = None) -> YAMLError:
        where = f"{self.name}:{line.no}" if line else self.name
        return YAMLError(f"{where}: {msg}")

    def peek(self) -> _Line | None:
        while self.i < len(self.lines):
            line = self.lines[self.i]
            if line is None:
                self.i += 1
                continue
            if line.indent < 0:
                raise self.error("tabs are not allowed in indentation", line)
            if line.text == "---" and line.indent == 0:
                self.i += 1
                continue
            return line
        return None

    @staticmethod
    def is_item(text: str) -> bool:
        return text == "-" or text.startswith("- ")

    def parse(self) -> Any:
        first = self.peek()
        if first is None:
            return None
        if first.indent != 0:
            raise self.error("document must start at column 0", first)
        if not self.is_item(first.text) and not _KEY_RE.match(first.text):
            value = self.scalar(first.text, first)
            self.i += 1
            if self.peek() is not None:
                raise self.error("unexpected content after scalar document", self.peek())
            return value
        value = self.block()
        rest = self.peek()
        if rest is not None:
            raise self.error("unexpected indentation or content", rest)
        return value

    def block(self) -> Any:
        line = self.peek()
        assert line is not None
        if self.is_item(line.text):
            return self.sequence(line.indent)
        return self.mapping(line.indent)

    def nested(self, parent_indent: int, allow_same_indent_seq: bool) -> Any:
        nxt = self.peek()
        if nxt is None:
            return None
        if nxt.indent > parent_indent:
            return self.block()
        if allow_same_indent_seq and nxt.indent == parent_indent and self.is_item(nxt.text):
            return self.sequence(parent_indent)
        return None

    def mapping(self, indent: int) -> dict:
        result: dict = {}
        while True:
            line = self.peek()
            if line is None or line.indent < indent:
                return result
            if line.indent > indent:
                raise self.error("unexpected indentation", line)
            if self.is_item(line.text):
                return result
            m = _KEY_RE.match(line.text)
            if not m:
                raise self.error(f"expected 'key: value', got {line.text!r}", line)
            key = m.group(1).strip()
            if key[0] in "\"'":
                key = key[1:-1]
            if key in result:
                raise self.error(f"duplicate key {key!r}", line)
            rest = line.text[m.end():].strip()
            self.i += 1
            if rest == "":
                result[key] = self.nested(indent, allow_same_indent_seq=True)
            elif rest in _BLOCK_STYLES:
                result[key] = self.block_string(indent, rest)
            else:
                result[key] = self.scalar(rest, line)

    def sequence(self, indent: int) -> list:
        result: list = []
        while True:
            line = self.peek()
            if line is None or line.indent < indent:
                return result
            if line.indent > indent:
                raise self.error("unexpected indentation", line)
            if not self.is_item(line.text):
                return result
            content = line.text[1:].lstrip(" ")
            offset = indent + (len(line.text) - len(content))
            if content == "":
                self.i += 1
                result.append(self.nested(indent, allow_same_indent_seq=False))
            elif self.is_item(content) or _KEY_RE.match(content):
                # Re-read this line as a block that starts at the content column.
                self.lines[self.i] = _Line(offset, content, line.no)
                result.append(self.block())
            elif content in _BLOCK_STYLES:
                self.i += 1
                result.append(self.block_string(indent, content))
            else:
                self.i += 1
                result.append(self.scalar(content, line))

    def block_string(self, parent_indent: int, style: str) -> str:
        collected: list[str] = []
        block_indent = None
        while self.i < len(self.raw_lines):
            raw = self.raw_lines[self.i]
            if raw.strip() == "":
                collected.append("")
                self.i += 1
                continue
            ind = len(raw) - len(raw.lstrip(" "))
            if ind <= parent_indent:
                break
            if block_indent is None:
                block_indent = ind
            if ind < block_indent:
                break
            collected.append(raw[block_indent:])
            self.i += 1
        while collected and collected[-1] == "":
            collected.pop()
        if style.startswith(">"):
            paragraphs: list[str] = []
            buf: list[str] = []
            for part in collected:
                if part == "":
                    paragraphs.append(" ".join(buf))
                    buf = []
                else:
                    buf.append(part)
            paragraphs.append(" ".join(buf))
            text = "\n".join(paragraphs)
        else:
            text = "\n".join(collected)
        if not style.endswith("-") and text:
            text += "\n"
        return text

    def scalar(self, text: str, line: _Line) -> Any:
        text = text.strip()
        if text.startswith('"'):
            if _find_closing(text, '"') != len(text) - 1:
                raise self.error("unterminated string or text after closing quote", line)
            try:
                return json.loads(text)
            except json.JSONDecodeError as exc:
                raise self.error(f"bad double-quoted string: {exc}", line) from None
        if text.startswith("'"):
            if _find_closing(text, "'") != len(text) - 1:
                raise self.error("unterminated string or text after closing quote", line)
            return text[1:-1].replace("''", "'")
        if text.startswith("["):
            if not text.endswith("]"):
                raise self.error("unterminated flow sequence", line)
            inner = text[1:-1].strip()
            if not inner:
                return []
            return [self.scalar(part, line) for part in _split_flow(inner, self, line)]
        if text.startswith("{"):
            if text.replace(" ", "") == "{}":
                return {}
            raise self.error("flow mappings are not supported; use block style", line)
        if text.startswith(("&", "*", "!")):
            raise self.error("anchors, aliases and tags are not supported", line)
        return _plain(text)


def _find_closing(text: str, quote: str) -> int:
    i = 1
    while i < len(text):
        ch = text[i]
        if quote == '"' and ch == "\\":
            i += 2
            continue
        if ch == quote:
            if quote == "'" and i + 1 < len(text) and text[i + 1] == "'":
                i += 2
                continue
            return i
        i += 1
    return -1


def _split_flow(inner: str, parser: _Parser, line: _Line) -> list[str]:
    parts: list[str] = []
    buf = ""
    quote = None
    i = 0
    while i < len(inner):
        ch = inner[i]
        if quote:
            buf += ch
            if ch == "\\" and quote == '"' and i + 1 < len(inner):
                buf += inner[i + 1]
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'" and buf.strip() == "":
            quote = ch
            buf += ch
        elif ch in "[{":
            raise parser.error("nested flow collections are not supported", line)
        elif ch == ",":
            parts.append(buf)
            buf = ""
        else:
            buf += ch
        i += 1
    if quote:
        raise parser.error("unterminated quote in flow sequence", line)
    if buf.strip():
        parts.append(buf)
    return parts


def _plain(text: str) -> Any:
    low = text.lower()
    if low in ("null", "~"):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    if _INT_RE.match(text):
        return int(text)
    if _FLOAT_RE.match(text):
        return float(text)
    return text


def loads(text: str, name: str = "<string>") -> Any:
    """Parse a YAML-subset document and return Python data."""
    return _Parser(text, name).parse()


def load_file(path) -> Any:
    p = Path(path)
    return loads(p.read_text(encoding="utf-8"), name=str(p))


# -- dumper -------------------------------------------------------------------
_SAFE_PLAIN = re.compile(r"^[A-Za-z_./(؀-ۿ][^\n#:\"'\[\]{},&*!|>%@`]*$")


def _fmt_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return repr(value)
    s = str(value)
    if s and s == s.strip() and _SAFE_PLAIN.match(s) and isinstance(_plain(s), str):
        return s
    return json.dumps(s, ensure_ascii=False)


def _dump(value: Any, indent: int, out: list[str]) -> None:
    pad = " " * indent
    if isinstance(value, dict):
        if not value:
            out.append(pad + "{}")
        for key, item in value.items():
            k = _fmt_scalar(str(key))
            if isinstance(item, (dict, list)) and item:
                out.append(f"{pad}{k}:")
                _dump(item, indent + 2, out)
            elif isinstance(item, list):
                out.append(f"{pad}{k}: []")
            elif isinstance(item, dict):
                out.append(f"{pad}{k}: {{}}")
            elif isinstance(item, str) and "\n" in item.rstrip("\n"):
                style = "|" if item.endswith("\n") else "|-"
                out.append(f"{pad}{k}: {style}")
                for part in item.rstrip("\n").split("\n"):
                    out.append((pad + "  " + part) if part else "")
            else:
                out.append(f"{pad}{k}: {_fmt_scalar(item)}")
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, (dict, list)) and item:
                sub: list[str] = []
                _dump(item, indent + 2, sub)
                out.append(f"{pad}- {sub[0][indent + 2:]}")
                out.extend(sub[1:])
            elif isinstance(item, list):
                out.append(f"{pad}- []")
            elif isinstance(item, dict):
                out.append(f"{pad}- {{}}")
            else:
                out.append(f"{pad}- {_fmt_scalar(item)}")
    else:
        out.append(pad + _fmt_scalar(value))


def dumps(value: Any) -> str:
    """Serialize dicts/lists/scalars into the same YAML subset."""
    out: list[str] = []
    _dump(value, 0, out)
    return "\n".join(out) + "\n"
