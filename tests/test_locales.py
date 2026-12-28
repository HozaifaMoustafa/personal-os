"""Phase 6: every translation is complete and keeps what the tools rely on."""
import datetime as dt
import re

import _common
import _yaml
import people
import pytest
import reminders
from conftest import ROOT, TODAY

LOCALES = ROOT / "templates" / "locales"
TRANSLATED = sorted((LOCALES / "ar" / "files").rglob("*.md"))
# Instructions Claude reads, and files whose English headings the tools look up.
ENGLISH_ONLY = {"root", "rules", "plans"}
FULL = {"mode": "full", "tracks": ["data-science"], "note_language": "ar", "people_enabled": True,
        "people": [{"name": "Dana", "type": "mentor", "cadence_days": 30}],
        "shared_lanes": ["opportunities", "networking", "learning-log"]}


def leaves(node, prefix=""):
    if isinstance(node, dict):
        return {k2: v2 for k, v in node.items() for k2, v2 in leaves(v, f"{prefix}{k}.").items()}
    return {prefix: node}


def tables(text):
    """Header cells and row lengths of every Markdown table."""
    return [l for l in text.splitlines() if l.startswith("|")]


def test_arabic_strings_are_complete_and_keep_variables():
    en = leaves(_yaml.load_file(LOCALES / "en" / "strings.yaml"))
    ar = leaves(_yaml.load_file(LOCALES / "ar" / "strings.yaml"))
    assert set(en) <= set(ar)
    for key, text in en.items():
        if key.startswith("briefs."):
            assert set(re.findall(r"{{.*?}}", ar[key])) == set(re.findall(r"{{.*?}}", text)), key
            assert re.search(r"[\u0600-\u06ff]", ar[key]) or ar[key].startswith("{{"), key


def test_every_note_template_and_lane_is_translated():
    want = {p.relative_to(ROOT / "templates").as_posix() for p in (ROOT / "templates").rglob("*.md")
            if p.relative_to(ROOT / "templates").parts[0] not in ENGLISH_ONLY | {"locales"}}
    have = {p.relative_to(LOCALES / "ar" / "files").as_posix() for p in TRANSLATED}
    assert want - have == {"lane/agent.md", "lane/track.md"}  # instructions; and a page with only shared strings
    assert not have - want
    ar = _yaml.load_file(LOCALES / "ar" / "strings.yaml")
    assert set(ar["lanes"]) == {p.stem for p in (ROOT / "lane_types").glob("*.yaml")}


@pytest.mark.parametrize("path", TRANSLATED, ids=lambda p: p.relative_to(LOCALES / "ar" / "files").as_posix())
def test_translated_file_matches_the_english_structure(path):
    text = path.read_text(encoding="utf-8")
    en = (ROOT / "templates" / path.relative_to(LOCALES / "ar" / "files")).read_text(encoding="utf-8")
    assert sorted(set(re.findall(r"{{.*?}}", text))) == sorted(set(re.findall(r"{{.*?}}", en)))
    assert text.count("\n#") == en.count("\n#")
    assert re.findall(r"<!-- personal-os:.*?-->", text) == re.findall(r"<!-- personal-os:.*?-->", en)
    assert [l.count("|") for l in tables(text)] == [l.count("|") for l in tables(en)]


@pytest.mark.parametrize("rel", ["courses/assignments.md", "jobs/applications.md",
                                 "opportunities/internships.md", "networking/contacts.md"])
def test_columns_read_by_tools_keep_their_names(rel):
    def keys(path):
        return [_common.column_key(c) for c in tables(path.read_text(encoding="utf-8"))[0].strip("|").split("|")]
    assert keys(LOCALES / "ar" / "files" / "lane" / rel) == keys(ROOT / "templates" / "lane" / rel)


def test_arabic_workspace_works_with_the_tools(run_setup):
    code, ws = run_setup(FULL)
    assert code == 0
    readme = (ws / "lanes" / "courses" / "README.md").read_text(encoding="utf-8")
    assert "# المقررات والواجبات" in readme and "Courses" not in readme
    assert "التدريب" in (ws / "lanes" / "opportunities" / "README.md").read_text(encoding="utf-8")
    assert "# Courses & Assignments agent" in (ws / ".claude" / "agents" / "courses.md").read_text(encoding="utf-8")
    today = dt.date.fromisoformat(TODAY)
    with open(ws / "lanes" / "courses" / "assignments.md", "a", encoding="utf-8") as fh:
        fh.write("| إحصاء | واجب 1 | 2026-12-10 | in progress |  |  |\n")
    due = reminders.run(ws, today, "deadline-digest")["deadline-digest"]
    assert any("إحصاء" in line for line in due)
    with open(ws / "lanes" / "networking" / "contacts.md", "a", encoding="utf-8") as fh:
        fh.write("| Omar | لقاء | نصيحة | email | to contact |  |\n")
    person = people.promote(ws, "Omar", "mentor", None, today)
    assert person.type == "mentor" and person.cadence_days == 30
    assert "ملاحظات" in (person.folder / "profile.md").read_text(encoding="utf-8")
    assert people.context(ws, "Omar", today)["notes"]
    assert "promoted to" in (ws / "lanes" / "networking" / "contacts.md").read_text(encoding="utf-8")
