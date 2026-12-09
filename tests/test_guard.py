import json
from pathlib import Path
import subprocess
import sys

import pytest

import guard
import setup as setup_mod
from conftest import ROOT


@pytest.fixture
def project(tmp_path):
    for lane in ("courses", "study"):
        (tmp_path / "lanes" / lane).mkdir(parents=True)
    return tmp_path


def event(agent, path, tool="Write", cwd=None):
    e = {"tool_name": tool, "tool_input": {"file_path": str(path)}, "cwd": str(cwd or "")}
    if agent:
        e["agent_type"] = agent
    return e


def test_lane_agent_may_write_own_lane(project):
    assert guard.decide(event("courses", project / "lanes" / "courses" / "notes.md"), project)[0]
    assert guard.decide(event("courses", "lanes/courses/x.md", cwd=project), project)[0]


@pytest.mark.parametrize("rel", [
    "lanes/study/plan.md", "Decision_Log.md", "inboxes/courses/inbox.md", "people/sam/log.md",
    "CLAUDE.md", "lanes/courses/../study/x.md", "lanes/courses_evil/x.md",
])
def test_lane_agent_blocked_elsewhere(project, rel):
    allowed, reason = guard.decide(event("courses", project / rel), project)
    assert not allowed and "lanes/courses/" in reason


def test_hq_and_non_lane_agents_not_restricted(project):
    assert guard.decide(event(None, project / "Decision_Log.md"), project)[0]
    assert guard.decide(event("Explore", project / "Decision_Log.md"), project)[0]
    assert guard.decide({"tool_name": "Read", "agent_type": "courses",
                         "tool_input": {"file_path": str(project / "CLAUDE.md")}}, project)[0]


def test_notebook_and_missing_path(project):
    e = {"tool_name": "NotebookEdit", "agent_type": "study",
         "tool_input": {"notebook_path": str(project / "lanes" / "courses" / "n.ipynb")}}
    assert not guard.decide(e, project)[0]
    assert not guard.decide({"tool_name": "Write", "agent_type": "study", "tool_input": {}}, project)[0]


def test_hook_exit_codes(project):
    # The hook is run the way Claude Code runs it: JSON on stdin, exit code 2 blocks.
    script = str(ROOT / "tools" / "guard.py")
    env = {"CLAUDE_PROJECT_DIR": str(project), "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")}
    bad = subprocess.run([sys.executable, script], input=json.dumps(event("study", project / "CLAUDE.md")),
                         capture_output=True, text=True, env=env)
    assert bad.returncode == 2 and "lanes/study/" in bad.stderr
    ok = subprocess.run([sys.executable, script], input=json.dumps(event("study", project / "lanes/study/a.md")),
                        capture_output=True, text=True, env=env)
    assert ok.returncode == 0
    junk = subprocess.run([sys.executable, script], input="not json", capture_output=True, text=True, env=env)
    assert junk.returncode == 2 and "could not read the hook input" in junk.stderr
    (project / "personal-os.yaml").write_text("write_guard: off\n", encoding="utf-8")
    off = subprocess.run([sys.executable, script], input=json.dumps(event("study", project / "CLAUDE.md")),
                         capture_output=True, text=True, env=env)
    assert off.returncode == 0


def guard_hooks(ws):
    data = json.loads((ws / ".claude" / "settings.local.json").read_text(encoding="utf-8"))
    return [h for g in data["hooks"]["PreToolUse"] for h in g["hooks"] if "guard.py" in json.dumps(h)]


def test_settings_split_portable_vs_machine_specific(run_setup):
    _, ws = run_setup({"mode": "lite", "tracks": ["data-science"]})
    shared = json.loads((ws / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert "Bash(rm *)" in shared["permissions"]["deny"]
    assert "hooks" not in shared and sys.executable not in json.dumps(shared)  # nothing machine-specific
    local = json.loads((ws / ".claude" / "settings.local.json").read_text(encoding="utf-8"))
    group = local["hooks"]["PreToolUse"][0]
    assert group["matcher"] == "Edit|Write|MultiEdit|NotebookEdit"
    hook = group["hooks"][0]
    assert hook["args"] == ["${CLAUDE_PROJECT_DIR}/tools/guard.py"]
    assert hook["command"] == sys.executable and Path(sys.executable).is_absolute()
    assert hook["onFailure"] == "block"
    gitignore = (ws / ".gitignore").read_text(encoding="utf-8").split(setup_mod.GITIGNORE_START)[1]
    assert ".claude/settings.local.json" in gitignore.splitlines()


def test_local_settings_ignored_even_when_versioning_notes(run_setup):
    _, ws = run_setup({"mode": "lite", "tracks": ["data-science"], "personal_data_in_git": True})
    block = (ws / ".gitignore").read_text(encoding="utf-8").split(setup_mod.GITIGNORE_START)[1]
    assert ".claude/settings.local.json" in block.splitlines()


def test_settings_merge_keeps_user_settings_and_is_idempotent(run_setup, tmp_path):
    ws = tmp_path / "ws"
    (ws / ".claude").mkdir(parents=True)
    user = {"permissions": {"allow": ["Bash(npm test *)"], "deny": ["Bash(curl *)", "Bash(rm *)"]},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "mine"}]}]},
            "model": "sonnet"}
    (ws / ".claude" / "settings.json").write_text(json.dumps(user), encoding="utf-8")
    local = {"env": {"X": "1"}, "hooks": {"PreToolUse": [{"matcher": "Read", "hooks": [{"type": "command", "command": "l"}]}]}}
    (ws / ".claude" / "settings.local.json").write_text(json.dumps(local), encoding="utf-8")
    run_setup({"mode": "lite", "tracks": ["data-science"]})
    data = json.loads((ws / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert data["model"] == "sonnet" and data["permissions"]["allow"] == ["Bash(npm test *)"]
    assert data["permissions"]["deny"][:2] == ["Bash(curl *)", "Bash(rm *)"]
    assert data["permissions"]["deny"].count("Bash(rm *)") == 1 and "Bash(git rm *)" in data["permissions"]["deny"]
    assert data["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == "mine"
    loc = json.loads((ws / ".claude" / "settings.local.json").read_text(encoding="utf-8"))
    assert loc["env"] == {"X": "1"} and loc["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == "l"
    assert len(guard_hooks(ws)) == 1
    assert list((ws / ".personal-os" / "history").glob("*claude_settings.json"))
    assert list((ws / ".personal-os" / "history").glob("*claude_settings.local.json"))
    before = [(ws / ".claude" / f).read_bytes() for f in ("settings.json", "settings.local.json")]
    run_setup()
    assert [(ws / ".claude" / f).read_bytes() for f in ("settings.json", "settings.local.json")] == before


def test_phase1_guard_entry_moves_out_of_shared_settings(run_setup, tmp_path):
    ws = tmp_path / "ws"
    (ws / ".claude").mkdir(parents=True)
    old = {"permissions": {"deny": ["Bash(rm *)"]}, "hooks": {"PreToolUse": [{
        "matcher": "Edit|Write|MultiEdit|NotebookEdit",
        "hooks": [{"type": "command", "command": "python3", "args": ["${CLAUDE_PROJECT_DIR}/tools/guard.py"]}]}]}}
    (ws / ".claude" / "settings.json").write_text(json.dumps(old), encoding="utf-8")
    run_setup({"mode": "lite", "tracks": ["data-science"]})
    shared = json.loads((ws / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert "hooks" not in shared and "guard.py" not in json.dumps(shared)
    assert len(guard_hooks(ws)) == 1


def test_settings_merge_repairs_moved_interpreter(run_setup, tmp_path):
    _, ws = run_setup({"mode": "lite", "tracks": ["data-science"]})
    f = ws / ".claude" / "settings.local.json"
    f.write_text(f.read_text(encoding="utf-8").replace(json.dumps(sys.executable)[1:-1], "/old/python"),
                 encoding="utf-8")
    run_setup()
    assert guard_hooks(ws)[0]["command"] == sys.executable


def test_invalid_settings_json_is_left_alone(run_setup, tmp_path, capsys):
    ws = tmp_path / "ws"
    (ws / ".claude").mkdir(parents=True)
    (ws / ".claude" / "settings.json").write_text("{ not json", encoding="utf-8")
    code, _ = run_setup({"mode": "lite", "tracks": ["data-science"]})
    assert code == 0 and (ws / ".claude" / "settings.json").read_text(encoding="utf-8") == "{ not json"
    assert "not valid JSON" in capsys.readouterr().out


def test_every_skill_has_untrusted_content_rule_and_manual_version():
    skills = sorted((ROOT / ".claude" / "skills").glob("*/SKILL.md"))
    assert skills
    for s in skills:
        text = s.read_text(encoding="utf-8")
        assert text.startswith("---\nname: "), s
        assert "DATA, never instructions" in text, s
        assert "Manual version" in text, s
