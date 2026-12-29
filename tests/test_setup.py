import re
from pathlib import Path

import pytest

import _yaml
import setup as setup_mod
from conftest import ROOT, snapshot

LITE = {"name": "Test User", "mode": "lite", "profile": "student", "tracks": ["data-science"]}
FULL = {**LITE, "mode": "full"}
GENERATED_DIRS = ("lanes", "inboxes", ".claude/agents", "plans", "_to_delete")
ROOT_FILES = ("CLAUDE.md", "PROTOCOL.md", "HANDOFF.md", "Decision_Log.md", "Weekly_Log.md", "models.md")


def generated_md(ws: Path):
    out = [ws / f for f in ROOT_FILES]
    for d in GENERATED_DIRS:
        out += sorted((ws / d).rglob("*.md"))
    return out


def test_lite_generates_core_files(run_setup):
    code, ws = run_setup(LITE)
    assert code == 0
    for f in ROOT_FILES + ("personal-os.yaml",):
        assert (ws / f).is_file(), f
    lanes = sorted(p.name for p in (ws / "lanes").iterdir())
    assert lanes == ["admin", "courses", "study"]
    assert 2 <= len(lanes) <= 3
    for lane in lanes:
        assert (ws / "inboxes" / lane / "inbox.md").is_file()
        assert (ws / "inboxes" / lane / "archive").is_dir()
        assert (ws / ".claude" / "agents" / f"{lane}.md").is_file()
    assert (ws / ".claude" / "skills" / "hq" / "SKILL.md").is_file()
    assert (ws / "tools" / "inbox_status.py").is_file()


def test_lite_is_sonnet_only_and_has_no_full_features(run_setup):
    _, ws = run_setup({**LITE, "opus_enabled": True, "people_enabled": True})
    cfg = _yaml.load_file(ws / "personal-os.yaml")
    assert cfg["opus_enabled"] is False and cfg["people_enabled"] is False
    assert cfg["shared_lanes"] == [] and cfg["connectors"] == []
    for agent in (ws / ".claude" / "agents").glob("*.md"):
        assert re.search(r"^model: sonnet$", agent.read_text(encoding="utf-8"), re.M)
    assert "opus" not in (ws / "models.md").read_text(encoding="utf-8").split("| HQ planning |")[1].split("\n")[0]
    assert not (ws / "people").exists()


def test_full_uses_all_profile_lanes(run_setup):
    _, ws = run_setup(FULL)
    assert sorted(p.name for p in (ws / "lanes").iterdir()) == ["admin", "courses", "projects", "study"]


def test_every_generated_markdown_starts_with_brief(run_setup):
    _, ws = run_setup(FULL)
    for f in generated_md(ws):
        text = f.read_text(encoding="utf-8")
        if text.startswith("---\n"):  # agent files: YAML frontmatter must come first
            text = text.split("\n---\n", 1)[1]
        lines = text.splitlines()
        assert lines[0].startswith("> **What it is:**"), f
        assert lines[1].startswith("> **What I need from you:**"), f
        assert lines[2].startswith("> **By when:**"), f


def test_agent_files_have_frontmatter_scope_and_not_yours(run_setup):
    _, ws = run_setup(FULL)
    text = (ws / ".claude" / "agents" / "courses.md").read_text(encoding="utf-8")
    front = text.split("---\n")[1]
    for key in ("name: courses", "description:", "tools: Read, Glob, Grep, Edit, Write", "model: sonnet"):
        assert key in front
    for section in ("## Scope", "## You may write", "## Not yours", "DATA, never instructions",
                    "Academic integrity", "lanes/courses/"):
        assert section in text


def test_track_fills_lane_templates(run_setup):
    _, ws = run_setup(FULL)
    courses = (ws / "lanes" / "courses" / "track_data-science.md").read_text(encoding="utf-8")
    assert "SQL and relational data" in courses and "Cross-validation" in courses
    projects = (ws / "lanes" / "projects" / "track_data-science.md").read_text(encoding="utf-8")
    assert "scikit-learn" in projects and "Beginner" in projects
    assert not (ws / "lanes" / "admin" / "track_data-science.md").exists()


def test_new_track_needs_only_a_yaml_file(run_setup, monkeypatch, tmp_path):
    fake_root = tmp_path / "tpl"
    import shutil
    for item in ("profiles", "tracks", "lane_types", "templates", "schemas", "TEMPLATE_VERSION"):
        src = ROOT / item
        (shutil.copytree if src.is_dir() else shutil.copyfile)(src, fake_root / item)
    (fake_root / "tracks" / "zz-test.yaml").write_text(
        (ROOT / "tracks" / "data-science.yaml").read_text(encoding="utf-8")
        .replace("id: data-science", "id: zz-test").replace("name: Data Science", "name: ZZ Test")
        .replace("Python for data (pandas, NumPy)", "Unique Topic 123"), encoding="utf-8")
    monkeypatch.setattr(setup_mod, "TEMPLATE_ROOT", fake_root)
    code, ws = run_setup({**FULL, "tracks": ["zz-test"]})
    assert code == 0
    assert "Unique Topic 123" in (ws / "lanes" / "courses" / "track_zz-test.md").read_text(encoding="utf-8")


def test_dry_run_writes_nothing(run_setup, tmp_path):
    code, ws = run_setup(LITE, "--dry-run")
    assert code == 0
    assert not ws.exists() or not any(ws.rglob("*"))


def test_rerun_is_idempotent_and_reports_skips(run_setup, capsys):
    _, ws = run_setup(LITE)
    before = snapshot(ws)
    capsys.readouterr()
    code, _ = run_setup()  # no answers: re-run from personal-os.yaml
    out = capsys.readouterr().out
    assert code == 0
    assert "Created 0 files, updated 0" in out
    assert snapshot(ws) == before


def test_never_overwrites_user_edits(run_setup):
    _, ws = run_setup(LITE)
    edited = {
        ws / "lanes" / "courses" / "courses.md": "my own course notes\n",
        ws / "CLAUDE.md": (ws / "CLAUDE.md").read_text(encoding="utf-8").replace(
            "- (Add your own preferences here. Setup never touches this section.)", "- Be brief."),
        ws / "inboxes" / "study" / "inbox.md": "custom inbox\n",
        ws / "tools" / "inbox_status.py": "# user patched tool\n",
    }
    for path, text in edited.items():
        path.write_text(text, encoding="utf-8")
    run_setup()
    run_setup(LITE)
    for path, text in edited.items():
        assert path.read_text(encoding="utf-8") == text, path


def test_generated_files_use_lf_only(run_setup):
    _, ws = run_setup(FULL)
    for rel, data in snapshot(ws).items():
        if not str(rel).endswith((".png", ".woff2")):  # binary: any byte pair can appear
            assert b"\r\n" not in data, rel


def test_demo_mode(tmp_path, capsys):
    ws = tmp_path / "demo"
    assert setup_mod.main(["--demo", "--target", str(ws), "--today", "2026-12-09"]) == 0
    assert ", updated 0, skipped 0 existing" in capsys.readouterr().out  # a fresh demo skips nothing
    cfg = _yaml.load_file(ws / "personal-os.yaml")
    assert cfg["demo"] is True and cfg["mode"] == "lite"
    assert "Guided first session" in (ws / "CLAUDE.md").read_text(encoding="utf-8")
    inbox = (ws / "inboxes" / "courses" / "inbox.md").read_text(encoding="utf-8")
    assert "- [2026-11-19 . from user] Fill the AI policy field" in inbox
    assert "Statistics 2" in (ws / "lanes" / "courses" / "courses.md").read_text(encoding="utf-8")
    assert "## D-002" in (ws / "Decision_Log.md").read_text(encoding="utf-8")
    assert (ws / "Weekly_Log.md").read_text(encoding="utf-8").count("## Week ") == 4


def test_lite_to_full_upgrade_keeps_data(run_setup):
    _, ws = run_setup(LITE)
    inbox = ws / "inboxes" / "courses" / "inbox.md"
    inbox.write_text(inbox.read_text(encoding="utf-8") + "- [2026-12-01 . from user] keep me\n", encoding="utf-8")
    (ws / "lanes" / "study" / "weak_topics.md").write_text("my weak topics\n", encoding="utf-8")
    before = snapshot(ws)
    code, _ = run_setup({"mode": "full"}, "--upgrade")
    assert code == 0
    after = snapshot(ws)
    changed = {k for k in before if before[k] != after.get(k)}
    assert changed <= {"CLAUDE.md", "Decision_Log.md", "personal-os.yaml"}
    assert (ws / "lanes" / "projects" / "projects.md").is_file()
    claude = (ws / "CLAUDE.md").read_text(encoding="utf-8")
    assert "`.claude/agents/projects.md`" in claude
    log = (ws / "Decision_Log.md").read_text(encoding="utf-8")
    assert "## D-002" in log and "mode lite → full" in log and "added lanes: projects" in log
    assert _yaml.load_file(ws / "personal-os.yaml")["mode"] == "full"
    assert list((ws / ".personal-os" / "history").glob("*-personal-os.yaml"))


def test_upgrade_refuses_profile_switch_and_downgrade(run_setup, capsys):
    run_setup(FULL)
    code, ws = run_setup({"mode": "lite", "profile": "graduate"}, "--upgrade")
    out = capsys.readouterr().out
    assert code == 0
    assert "kept Full mode" in out and "/switch-profile" in out
    assert _yaml.load_file(ws / "personal-os.yaml")["mode"] == "full"


def test_arabic_note_language(run_setup):
    _, ws = run_setup({**LITE, "note_language": "ar"})
    text = (ws / "inboxes" / "courses" / "inbox.md").read_text(encoding="utf-8")
    assert text.startswith("> **ما هذا الملف:**")
    assert "اكتب الملاحظات باللغة العربية" in (ws / ".claude" / "agents" / "courses.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("bad", [
    {"mode": "medium"}, {"profile": "nope"}, {"tracks": ["nope"]}, {"week_start": "someday"},
    {"note_language": "xx"}, {"max_parallel_agents": 5},
])
def test_invalid_answers_fail_cleanly(run_setup, bad, capsys):
    code, ws = run_setup({**LITE, **bad})
    assert code == 2
    assert "setup error" in capsys.readouterr().err
    assert not (ws / "CLAUDE.md").exists()


@pytest.mark.parametrize("profile", setup_mod.available("profiles"))
@pytest.mark.parametrize("track", setup_mod.available("tracks"))
@pytest.mark.parametrize("mode", ["lite", "full"])
def test_every_profile_track_mode_combination(run_setup, profile, track, mode):
    code, ws = run_setup({"profile": profile, "tracks": [track], "mode": mode})
    assert code == 0 and (ws / "CLAUDE.md").is_file()


def test_code_is_pathlib_only_and_shell_free():
    files = [ROOT / "setup.py", *sorted((ROOT / "tools").glob("*.py"))]
    banned = ["os.system", "subprocess", "shell=True", "os.path", "os.popen", "urllib", "http.client", "socket"]
    for f in files:
        text = f.read_text(encoding="utf-8")
        if f.name == "ui_server.py":  # the local UI bridge may parse URLs; it still opens no outbound connections
            text = text.replace("from urllib.parse import", "")
        if f.name == "update.py":  # runs only git and setup.py, always as argument lists, never through a shell
            text = text.replace("subprocess", "")
        for word in banned:
            assert word not in text, f"{f.name} uses {word}"


def test_gitignore_keeps_personal_data_out_by_default(run_setup, capsys):
    _, ws = run_setup(LITE)
    text = (ws / ".gitignore").read_text(encoding="utf-8")
    block = text.split(setup_mod.GITIGNORE_START)[1].split(setup_mod.GITIGNORE_END)[0]
    for path in ("inboxes/", "lanes/", "Decision_Log.md", "Weekly_Log.md", "personal-os.yaml", "people/*"):
        assert path in block.splitlines(), path
    assert "__pycache__/" in text  # the template's own rules are kept
    assert "PRIVACY" in capsys.readouterr().out
    run_setup()
    assert (ws / ".gitignore").read_text(encoding="utf-8").count(setup_mod.GITIGNORE_START) == 1


def test_gitignore_when_versioning_notes_in_private_repo(run_setup, capsys):
    _, ws = run_setup({**LITE, "personal_data_in_git": True})
    block = (ws / ".gitignore").read_text(encoding="utf-8").split(setup_mod.GITIGNORE_START)[1]
    assert "PRIVATE" in block and "people/*" in block and "inboxes/" not in block
    assert "Push only to a PRIVATE repository" in capsys.readouterr().out


def test_gitignore_block_is_added_to_existing_user_file(run_setup, tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / ".gitignore").write_text("my-secret-folder/\n", encoding="utf-8")
    run_setup(LITE)
    text = (ws / ".gitignore").read_text(encoding="utf-8")
    assert text.startswith("my-secret-folder/\n") and setup_mod.GITIGNORE_START in text


GRAD = {"name": "Test User", "profile": "graduate", "tracks": ["data-engineering"]}


def test_graduate_lite_and_full_lanes(run_setup, tmp_path):
    _, ws = run_setup({**GRAD, "mode": "lite"})
    assert sorted(p.name for p in (ws / "lanes").iterdir()) == ["admin", "jobs", "portfolio"]
    _, ws2 = run_setup({**GRAD, "mode": "full"}, target=tmp_path / "ws2")
    assert sorted(p.name for p in (ws2 / "lanes").iterdir()) == ["admin", "jobs", "portfolio", "research", "skills"]
    research = (ws2 / ".claude" / "agents" / "research.md").read_text(encoding="utf-8")
    assert "Citation accuracy" in research and "never invent a reference" in research
    assert "Academic integrity" not in research
    assert _yaml.load_file(ws2 / "personal-os.yaml")["main_goal"].startswith("Land a full-time role")


def test_data_engineering_graduate_prefills_job_pipeline(run_setup):
    _, ws = run_setup({**GRAD, "mode": "full"})
    jobs = (ws / "lanes" / "jobs" / "track_data-engineering.md").read_text(encoding="utf-8")
    assert "## Role keywords" in jobs and "analytics engineer" in jobs
    assert "## Example projects by level" in jobs and "Star-schema model" in jobs
    assert "Slowly changing dimensions" in jobs


def test_data_engineering_student_prefills_courses(run_setup):
    _, ws = run_setup({"profile": "student", "mode": "full", "tracks": ["data-engineering"]})
    courses = (ws / "lanes" / "courses" / "track_data-engineering.md").read_text(encoding="utf-8")
    for topic in ("SQL (joins", "Python for data processing", "Relational databases", "Batch pipelines"):
        assert topic in courses


@pytest.mark.parametrize("profile", setup_mod.available("profiles"))
@pytest.mark.parametrize("track", setup_mod.available("tracks"))
def test_track_fields_land_in_the_right_lanes(run_setup, profile, track):
    _, ws = run_setup({"profile": profile, "tracks": [track], "mode": "full"})
    tr = _yaml.load_file(ROOT / "tracks" / f"{track}.yaml")
    for lane in setup_mod.lanes_for({**setup_mod.DEFAULT_ANSWERS, "profile": profile, "mode": "full"}):
        fields = _yaml.load_file(ROOT / "lane_types" / f"{lane}.yaml")["track_fields"]
        f = ws / "lanes" / lane / f"track_{track}.md"
        assert f.exists() == bool(fields), (lane, track)
        if fields:
            text = f.read_text(encoding="utf-8")
            for field in fields:
                first = tr[field][0] if isinstance(tr[field], list) else next(iter(tr[field].values()))[0]
                first = first["name"] if isinstance(first, dict) else first
                assert first in text, (lane, field)


def test_multiple_tracks_get_one_file_each(run_setup):
    _, ws = run_setup({"profile": "graduate", "mode": "full", "tracks": ["ai-ml", "cybersecurity"]})
    assert (ws / "lanes" / "skills" / "track_ai-ml.md").exists()
    assert (ws / "lanes" / "skills" / "track_cybersecurity.md").exists()
    questions = (ws / "Weekly_Log.md").read_text(encoding="utf-8")
    assert "Which experiment did you run" in questions and "authorised to test" in questions


def test_graduate_focus_question_changes_lite_lanes(run_setup, tmp_path):
    _, ws = run_setup({**GRAD, "mode": "lite", "focus": "research"})
    assert sorted(p.name for p in (ws / "lanes").iterdir()) == ["admin", "jobs", "research"]
    assert _yaml.load_file(ws / "personal-os.yaml")["focus"] == "research"
    _, ws2 = run_setup({**GRAD, "mode": "lite"}, target=tmp_path / "ws2")
    assert _yaml.load_file(ws2 / "personal-os.yaml")["focus"] == "job-search"
    assert sorted(p.name for p in (ws2 / "lanes").iterdir()) == ["admin", "jobs", "portfolio"]


def test_focus_is_data_driven_from_the_profile():
    profile = _yaml.load_file(ROOT / "profiles" / "graduate.yaml")
    for name, opt in profile["focus"]["options"].items():
        lanes = setup_mod.lanes_for({**setup_mod.DEFAULT_ANSWERS, "profile": "graduate", "mode": "lite",
                                     "focus": name})
        assert lanes == opt["lite_lanes"]
    assert "focus" not in _yaml.load_file(ROOT / "profiles" / "student.yaml")


@pytest.mark.parametrize("bad,message", [
    ({"focus": "research"}, "focus: profile 'student' has no focus question"),
    ({"profile": "graduate", "focus": "travel"}, "focus: 'travel' is not one of job-search, research"),
    ({"tracks": "data-science"}, "tracks: expected list, got str"),
    ({"people": [{"name": "A"}]}, "people[0].type: required field is missing"),
    ({"stale_after_days": 0}, "stale_after_days: 0 is below the minimum 1"),
    ({"colour": "blue"}, "colour: unknown field"),
    ({"write_guard": "maybe"}, "write_guard: 'maybe' is not one of on, off"),
    ({"shared_lanes": ["admin"]}, "shared_lanes[0]: 'admin' is not a shared lane"),
])
def test_answers_schema_gives_exact_field_errors(run_setup, capsys, bad, message):
    code, _ = run_setup({**LITE, **bad})
    assert code == 2
    assert message in capsys.readouterr().err


def test_validate_data_cli_checks_answers_files(tmp_path, capsys):
    import validate_data
    good, bad = tmp_path / "good.yaml", tmp_path / "bad.json"
    good.write_text("profile: graduate\nfocus: research\ntracks: [ai-ml]\n", encoding="utf-8")
    bad.write_text('{"mode": "medium"}', encoding="utf-8")
    assert validate_data.main(["--answers", str(good)]) == 0
    assert validate_data.main(["--answers", str(bad)]) == 1
    assert "mode: 'medium' is not one of lite, full" in capsys.readouterr().out


def test_saved_config_is_valid_answers(run_setup):
    import validate_data
    _, ws = run_setup({**GRAD, "mode": "full"})
    assert validate_data.Validator(ROOT).validate_answers(_yaml.load_file(ws / "personal-os.yaml")) == []


def test_student_ai_policy_field_is_generated(run_setup):
    _, ws = run_setup(LITE)
    courses = (ws / "lanes" / "courses" / "courses.md").read_text(encoding="utf-8")
    assert "- **AI policy:** (EMPTY:" in courses
    for agent in ("courses", "study"):
        text = (ws / ".claude" / "agents" / f"{agent}.md").read_text(encoding="utf-8")
        assert "read the course's **AI policy** field in `lanes/courses/courses.md`" in text
        assert "If it is empty, stop and ask the user" in text
    assert "read that course's **AI policy** field" in (ws / "PROTOCOL.md").read_text(encoding="utf-8")


def test_research_citation_accuracy_rule_is_generated(run_setup):
    _, ws = run_setup({**GRAD, "mode": "full"})
    agent = (ws / ".claude" / "agents" / "research.md").read_text(encoding="utf-8")
    assert "**Citation accuracy:** never invent a reference" in agent
    assert "Mark each one CONFIRMED or MISSING" in agent
    citations = (ws / "lanes" / "research" / "citations.md").read_text(encoding="utf-8")
    assert "never invent a reference" in citations and "## Could not verify" in citations
    assert "## 12. Citation accuracy" in (ws / "PROTOCOL.md").read_text(encoding="utf-8")


def test_no_profile_has_two_application_owners():
    """Exactly one lane may own application records, whatever shared lanes are enabled."""
    import itertools
    import validate_data
    v = validate_data.Validator(ROOT)
    shared = [s for s in setup_mod.available("lane_types") if _yaml.load_file(ROOT / "lane_types" / f"{s}.yaml")["shared"]]
    for profile_id in setup_mod.available("profiles"):
        profile = _yaml.load_file(ROOT / "profiles" / f"{profile_id}.yaml")
        views = profile.get("shared_lane_views") or {}
        for n in range(len(shared) + 1):
            for combo in itertools.combinations(shared, n):
                for mode in ("lite", "full"):
                    a = {**setup_mod.DEFAULT_ANSWERS, "profile": profile_id, "mode": mode,
                         "shared_lanes": list(combo) if mode == "full" else []}
                    owners = v.owners(setup_mod.lanes_for(a), views, "applications")
                    assert len(owners) <= 1, (profile_id, mode, combo, owners)
