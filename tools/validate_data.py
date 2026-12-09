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
import json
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

    def lane(self, lane_id: str) -> dict:
        return _yaml.load_file(self.root / "lane_types" / f"{lane_id}.yaml")

    def owners(self, lanes: list[str], views: dict, record: str) -> list[str]:
        """Lanes that own a record kind, taking each shared lane's view into account."""
        out = []
        for lane_id in lanes:
            lt = self.lane(lane_id)
            owns = lt.get("owns") or []
            view = views.get(lane_id)
            if view and lt.get("views", {}).get(view):
                owns = lt["views"][view].get("owns") or []
            if record in owns:
                out.append(lane_id)
        return out

    def _cross_profile(self, data: dict, errors: list[str]) -> None:
        missing = [l for l in data["lite_lanes"] if l not in data["lanes"]]
        if missing:
            errors.append(f"lite_lanes: {', '.join(missing)} not in lanes")
        focus = data.get("focus")
        if focus:
            if focus["default"] not in focus["options"]:
                errors.append(f"focus.default: '{focus['default']}' is not one of the options")
            for name, opt in focus["options"].items():
                extra = [l for l in opt["lite_lanes"] if l not in data["lanes"]]
                if extra:
                    errors.append(f"focus.options.{name}.lite_lanes: {', '.join(extra)} not in lanes")
        lite_sets = [data["lite_lanes"]] + [o["lite_lanes"] for o in (focus or {}).get("options", {}).values()]
        for lane_id in sorted(p.stem for p in (self.root / "lane_types").glob("*.yaml")):
            views_def = self.lane(lane_id).get("views") or {}
            if not views_def:
                continue
            chosen = (data.get("shared_lane_views") or {}).get(lane_id)
            if chosen is None:
                errors.append(f"shared_lane_views: missing a view for '{lane_id}' ({', '.join(views_def)})")
            elif chosen not in views_def:
                errors.append(f"shared_lane_views.{lane_id}: '{chosen}' is not one of {', '.join(views_def)}")
            else:
                target = views_def[chosen].get("handoff_to")
                if target and any(target not in s for s in [data["lanes"], *lite_sets]):
                    errors.append(f"shared_lane_views.{lane_id}: view '{chosen}' hands off to '{target}', "
                                  "which must be in lanes and in every Lite lane set")
        # One owner of application records, whatever shared lanes the user enables.
        shared = sorted(p.stem for p in (self.root / "lane_types").glob("*.yaml") if self.lane(p.stem).get("shared"))
        views = data.get("shared_lane_views") or {}
        owners = self.owners(list(data["lanes"]) + shared, views, "applications")
        if len(owners) > 1:
            errors.append(f"applications are owned by more than one lane ({', '.join(owners)}); "
                          "exactly one lane may own application records")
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

    def _cross_connector(self, data: dict, errors: list[str]) -> None:
        for i, url in enumerate(data["docs"]):
            if not url.startswith("https://code.claude.com/docs/"):
                errors.append(f"docs[{i}]: '{url}' is not an official Claude Code docs page (https://code.claude.com/docs/...)")
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", data["checked_on"]):
            errors.append(f"checked_on: '{data['checked_on']}' must be YYYY-MM-DD")
        if data["kind"] != "local-tool" and data["entry_point"] != "capture":
            errors.append("entry_point: connectors that bring data in must use 'capture' "
                          "(everything enters through inboxes/_capture/)")
        secretish = re.compile(r"(Bearer\s+(?!YOUR_|<)[A-Za-z0-9._-]{12,}|gh[pousr]_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,})")
        for i, step in enumerate(data["setup_steps"]):
            if secretish.search(step):
                errors.append(f"setup_steps[{i}]: looks like a real credential; use a placeholder such as YOUR_TOKEN")

    def _cross_lane_type(self, data: dict, errors: list[str]) -> None:
        if data.get("views") and not data["shared"]:
            errors.append("views: only shared lanes have views")

    def validate_answers(self, data: Any, label: str = "answers") -> list[str]:
        """Validate setup answers (or personal-os.yaml) against schemas/answers.yaml."""
        if not isinstance(data, dict):
            return [f"{label}: the answers must be a mapping"]
        errors: list[str] = []
        self.check(self.schema("answers"), data, "", errors)
        if not errors:
            self._cross_answers(data, errors)
        return [f"{label}: {e}" for e in errors]

    def _cross_answers(self, data: dict, errors: list[str]) -> None:
        lang = data.get("note_language")
        if lang and not (self.root / "templates" / "locales" / lang / "strings.yaml").is_file():
            langs = sorted(p.parent.name for p in (self.root / "templates" / "locales").glob("*/strings.yaml"))
            errors.append(f"note_language: '{lang}' is not one of {', '.join(langs)}")
        focus = data.get("focus")
        if focus:
            profile = _yaml.load_file(self.root / "profiles" / f"{data.get('profile', 'student')}.yaml")
            options = (profile.get("focus") or {}).get("options") or {}
            if not options:
                errors.append(f"focus: profile '{profile['id']}' has no focus question")
            elif focus not in options:
                errors.append(f"focus: '{focus}' is not one of {', '.join(options)}")
        for key in ("shared_lanes", "extra_lanes"):
            for i, lane in enumerate(data.get(key) or []):
                shared = bool(self.lane(lane).get("shared"))
                if key == "shared_lanes" and not shared:
                    errors.append(f"{key}[{i}]: '{lane}' is not a shared lane")

    def validate_all(self) -> dict[str, list[str]]:
        results: dict[str, list[str]] = {}
        for folder in KINDS:
            for path in sorted((self.root / folder).glob("*.yaml")):
                results[f"{folder}/{path.name}"] = self.validate_file(path)
        for path in sorted((self.root / "examples").glob("*/answers.yaml")):
            rel = path.relative_to(self.root).as_posix()
            try:
                results[rel] = self.validate_answers(_yaml.load_file(path), rel)
            except _yaml.YAMLError as exc:
                results[rel] = [f"{rel}: {exc}"]
        return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="*", type=Path, help="specific files (default: all data files)")
    ap.add_argument("--answers", type=Path, action="append", default=[],
                    help="validate a setup answers file (.yaml or .json) or personal-os.yaml")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = ap.parse_args(argv)
    _common.safe_stdout()
    v = Validator(args.root.resolve())
    if args.files or args.answers:
        results = {str(f): v.validate_file(f.resolve()) for f in args.files}
        for f in args.answers:
            try:
                text = f.read_text(encoding="utf-8")
                data = json.loads(text) if f.suffix.lower() == ".json" else _yaml.loads(text, str(f))
            except (OSError, ValueError) as exc:
                results[str(f)] = [f"{f}: {exc}"]
                continue
            results[str(f)] = v.validate_answers(data, str(f))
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
