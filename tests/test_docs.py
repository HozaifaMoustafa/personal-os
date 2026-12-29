"""Phase 6: the docs only point at things that exist."""
import re

import pytest
from conftest import ROOT

GUIDES = [ROOT / n for n in ("README.md", "START_HERE.md", "CONTRIBUTING.md", "schemas/README.md")]
GUIDES += sorted((ROOT / "docs").glob("*.md"))
SKILLS = {p.parent.name for p in (ROOT / ".claude" / "skills").glob("*/SKILL.md")}


@pytest.mark.parametrize("path", GUIDES, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_links_and_tools_exist(path):
    text = path.read_text(encoding="utf-8")
    for link in re.findall(r"\]\((?!https?:|#)([^)#]+)", text):
        assert (path.parent / link).exists(), link
    for tool in re.findall(r"tools/\w+\.py", text):
        assert (ROOT / tool).is_file(), tool


def test_every_mentioned_command_has_a_skill():
    files = [*GUIDES, *ROOT.glob("templates/**/*.md"), *ROOT.glob("templates/**/*.yaml"),
             *ROOT.glob(".claude/skills/*/SKILL.md")]
    for path in files:  # /mcp is built into Claude Code
        for cmd in re.findall(r"`/([a-z][a-z-]+)[^`/]*`", path.read_text(encoding="utf-8")):
            assert cmd in SKILLS | {"mcp"}, f"{path.relative_to(ROOT)}: /{cmd}"
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert not {s for s in SKILLS if f"`/{s}`" not in readme}


def test_guides_ship_with_a_workspace(run_setup):
    _, ws = run_setup({"mode": "lite", "tracks": ["data-science"]})
    assert (ws / "START_HERE.md").is_file() and (ws / "docs" / "capture-shortcuts.md").is_file()


# ----------------------------------------------------------------- the maintainer's portfolio card
def test_portfolio_card_has_the_fields_the_site_reads():
    text = (ROOT / "PORTFOLIO.md").read_text(encoding="utf-8")
    assert text.startswith("---\n")
    card = dict(line.split(": ", 1) for line in text.split("---\n")[1].splitlines())
    assert list(card) == ["title", "status", "building", "summary", "stack", "updated"]
    assert len(card["status"]) <= 90 and len(card["summary"]) <= 260
    assert (ROOT / "TEMPLATE_VERSION").read_text(encoding="utf-8").strip() in card["status"]
    assert card["building"] in ("true", "false")
    assert re.fullmatch(r"\[[^\[\]]+\]", card["stack"]) and len(card["stack"].split(",")) <= 14
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", card["updated"])


def test_portfolio_and_brand_stay_out_of_workspaces():
    import setup as setup_mod
    import update
    shipped = {*setup_mod.RUNTIME_ITEMS, *update.REPO_ITEMS}
    assert not shipped & {"PORTFOLIO.md", "brand", "website", "vercel.json", "pyproject.toml"}
