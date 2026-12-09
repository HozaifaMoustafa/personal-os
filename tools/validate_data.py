#!/usr/bin/env python3
"""Validate personal-os data files against their schemas. Works standalone.

    python tools/validate_data.py            # all data files; exit 1 on any error
    python tools/validate_data.py tracks/my-track.yaml

Each `<folder>/*.yaml` is checked against `schemas/<kind>.yaml`, written in the
mini-schema language documented in schemas/README.md. Error messages name the
file and the exact field, e.g. `tracks/x.yaml: topics[2].stage: expected int, got str`.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
import _yaml  # noqa: E402

# data folder -> schema name
KINDS = {
    "profiles": "profile",
    "tracks": "track",
    "lane_types": "lane_type",
    "connectors": "connector",
    "people_types": "people_type",
}
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TYPE_NAMES = {"str": "str", "slug": "str", "int": "int", "bool": "bool", "list": "list", "map": "map"}


def _type_of(value: Any) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "map"
    return "null" if value is None else type(value).__name__


class Validator:
    def __init__(self, root: Path):
        self.root = Path(root)
        self._schemas: dict[str, dict] = {}

    # -- lookups ---------------------------------------------------------
    def schema(self, name: str) -> dict:
        if name not in self._schemas:
            path = self.root / "schemas" / f"{name}.yaml"
            if not path.exists():
                raise FileNotFoundError(f"missing schema file schemas/{name}.yaml")
            self._schemas[name] = _yaml.load_file(path)
        return self._schemas[name]

    def ids(self, folder: str) -> set[str]:
        return {p.stem for p in (self.root / folder).glob("*.yaml")}

    # -- generic node check ----------------------------------------------
    def check(self, node: dict, value: Any, where: str, errors: list[str]) -> None:
        kind = node.get("type", "any")
        if kind != "any":
            actual = _type_of(value)
            if actual != TYPE_NAMES.get(kind, kind):
                errors.append(f"{where}: expected {kind}, got {actual}")
                return
        if kind == "slug" and not SLUG_RE.match(value):
            errors.append(f"{where}: '{value}' is not a slug (lowercase letters, digits and '-')")
        if "enum" in node and value not in node["enum"]:
            errors.append(f"{where}: '{value}' is not one of {', '.join(map(str, node['enum']))}")
        if kind == "int":
            if "min" in node and value < node["min"]:
                errors.append(f"{where}: {value} is below the minimum {node['min']}")
            if "max" in node and value > node["max"]:
                errors.append(f"{where}: {value} is above the maximum {node['max']}")
        if "ref" in node and isinstance(value, str) and value not in self.ids(node["ref"]):
            errors.append(f"{where}: '{value}' does not exist in {node['ref']}/")
        if node.get("template_ref") and isinstance(value, str) and not (self.root / "templates" / value).is_file():
            errors.append(f"{where}: template file templates/{value} does not exist")
        if node.get("rule_ref") and isinstance(value, str) and not (
                self.root / "templates" / "rules" / f"{value}.md").is_file():
            errors.append(f"{where}: rule '{value}' has no file templates/rules/{value}.md")
        if "field_of" in node and isinstance(value, str):
            fields = self.schema(node["field_of"]).get("fields", {})
            if value not in fields:
                errors.append(f"{where}: '{value}' is not a {node['field_of']} field "
                              f"({', '.join(sorted(fields))})")
        if kind == "list":
            n = len(value)
            if "min_items" in node and n < node["min_items"]:
                errors.append(f"{where}: needs at least {node['min_items']} item(s), has {n}")
            if "max_items" in node and n > node["max_items"]:
                errors.append(f"{where}: allows at most {node['max_items']} item(s), has {n}")
            if node.get("unique"):
                seen = set()
                for item in value:
                    key = repr(item)
                    if key in seen:
                        errors.append(f"{where}: duplicate item {item!r}")
                    seen.add(key)
            if "items" in node:
                for i, item in enumerate(value):
                    self.check(node["items"], item, f"{where}[{i}]", errors)
        if kind == "map":
            fields = node.get("fields") or {}
            for key, sub in fields.items():
                if sub.get("required") and key not in value:
                    errors.append(f"{where}.{key}: required field is missing".lstrip("."))
            for key, item in value.items():
                path = f"{where}.{key}".lstrip(".")
                if key in fields:
                    if item is None and not fields[key].get("required"):
                        continue
                    self.check(fields[key], item, path, errors)
                elif "values" in node:
                    self.check(node["values"], item, path, errors)
                elif fields and not node.get("allow_extra"):
                    errors.append(f"{path}: unknown field (allowed: {', '.join(fields)})")
                if "keys_ref" in node and key not in self.ids(node["keys_ref"]):
                    errors.append(f"{path}: '{key}' does not exist in {node['keys_ref']}/")

    # -- per-file --------------------------------------------------------
    def validate_file(self, path: Path) -> list[str]:
        path = Path(path)
        folder = path.parent.name
        rel = f"{folder}/{path.name}"
        if folder not in KINDS:
            return [f"{rel}: not a data folder ({', '.join(KINDS)})"]
        try:
            data = _yaml.load_file(path)
        except (_yaml.YAMLError, OSError) as exc:
            return [f"{rel}: {exc}"]
        errors: list[str] = []
        if not isinstance(data, dict):
            return [f"{rel}: the file must contain a mapping"]
        self.check(self.schema(KINDS[folder]), data, "", errors)
        if data.get("id") != path.stem:
            errors.append(f"id: '{data.get('id')}' must equal the file name '{path.stem}'")
        extra = getattr(self, f"_cross_{KINDS[folder]}", None)
        if extra and not errors:
            extra(data, errors)
        return [f"{rel}: {e}" for e in errors]

    def _cross_profile(self, data: dict, errors: list[str]) -> None:
        missing = [l for l in data["lite_lanes"] if l not in data["lanes"]]
        if missing:
            errors.append(f"lite_lanes: {', '.join(missing)} not in lanes")
        for lane in data.get("shared_lane_views") or {}:
            lt = _yaml.load_file(self.root / "lane_types" / f"{lane}.yaml")
            if not lt.get("shared"):
                errors.append(f"shared_lane_views.{lane}: '{lane}' is not a shared lane")
        for lane in data["lanes"]:
            lt = _yaml.load_file(self.root / "lane_types" / f"{lane}.yaml")
            if lt.get("shared"):
                errors.append(f"lanes: '{lane}' is a shared lane; users enable it in setup instead")

    def _cross_track(self, data: dict, errors: list[str]) -> None:
        stages = [t["stage"] for t in data["topics"]]
        for i in range(1, len(stages)):
            if stages[i] < stages[i - 1]:
                errors.append(f"topics[{i}].stage: {stages[i]} comes after stage {stages[i - 1]}; "
                              "topics must be in learning order")
                break

    def _cross_lane_type(self, data: dict, errors: list[str]) -> None:
        if data.get("views") and not data["shared"]:
            errors.append("views: only shared lanes have views")

    def validate_all(self) -> dict[str, list[str]]:
        results: dict[str, list[str]] = {}
        for folder in KINDS:
            for path in sorted((self.root / folder).glob("*.yaml")):
                results[f"{folder}/{path.name}"] = self.validate_file(path)
        return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="*", type=Path, help="specific files (default: all data files)")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = ap.parse_args(argv)
    _common.safe_stdout()
    v = Validator(args.root.resolve())
    if args.files:
        results = {str(f): v.validate_file(f.resolve()) for f in args.files}
    else:
        results = v.validate_all()
    bad = {k: e for k, e in results.items() if e}
    for errs in bad.values():
        for e in errs:
            print(f"ERROR {e}")
    print(f"{len(results) - len(bad)} of {len(results)} data files valid.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
