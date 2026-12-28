"""Phase 6: tools/update.py brings a workspace to a newer template without losing edits."""
import json
import shutil
import subprocess
import sys

import pytest
from conftest import ROOT, TODAY, snapshot

import setup as setup_mod

ANSWERS = {"name": "Sam", "mode": "lite", "profile": "student", "tracks": ["data-science"]}
NOTES = ["lanes/courses/courses.md", "inboxes/courses/inbox.md", "Weekly_Log.md", "HANDOFF.md"]


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args],
                   check=True, capture_output=True)


def commit(repo):
    git(repo, "add", "-A", "-f")
    git(repo, "commit", "-q", "-m", "x")


def edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{old!r} not in {path}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


def append(path, text):
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


@pytest.fixture(scope="module")
def pristine(tmp_path_factory):
    """A template repo with version 1 committed, and a workspace made from it."""
    base = tmp_path_factory.mktemp("update")
    src = base / "src"
    for item in setup_mod.RUNTIME_ITEMS:
        a, b = ROOT / item, src / item
        b.parent.mkdir(parents=True, exist_ok=True)
        if a.is_dir():
            shutil.copytree(a, b, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copyfile(a, b)
    git(base, "init", "-q", str(src))
    commit(src)
    (base / "a.json").write_text(json.dumps(ANSWERS), encoding="utf-8")
    subprocess.run([sys.executable, "-B", str(src / "setup.py"), "--answers", str(base / "a.json"),
                    "--target", str(base / "ws"), "--today", TODAY], check=True, capture_output=True)
    return base


@pytest.fixture
def env(pristine, tmp_path):
    for name in ("src", "ws"):
        shutil.copytree(pristine / name, tmp_path / name)
    return tmp_path / "src", tmp_path / "ws"


def update(src, ws, *args):
    r = subprocess.run([sys.executable, "-B", str(src / "tools" / "update.py"), "--target", str(ws),
                        "--today", TODAY, *args], capture_output=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


def release(src, version="9.0.0"):
    (src / "TEMPLATE_VERSION").write_text(version + "\n", encoding="utf-8", newline="\n")
    commit(src)


def test_plan_writes_nothing_and_apply_updates_unedited_files(env):
    src, ws = env
    append(src / "tools" / "radar.py", "# v2\n")
    (src / "tools" / "brand_new.py").write_text("# new\n", encoding="utf-8")
    edit(src / "templates" / "root" / "PROTOCOL.md", "# ", "# New ")
    release(src)
    before = snapshot(ws)
    code, out = update(src, ws)
    assert code == 0 and "Nothing was changed" in out and snapshot(ws) == before
    code, out = update(src, ws, "--apply")
    assert code == 0, out
    assert (ws / "tools" / "radar.py").read_text(encoding="utf-8").endswith("# v2\n")
    assert (ws / "tools" / "brand_new.py").is_file()
    assert "# New " in (ws / "PROTOCOL.md").read_text(encoding="utf-8")
    assert "template_version: 9.0.0" in (ws / "personal-os.yaml").read_text(encoding="utf-8").replace('"', "")
    assert "9.0.0" in (ws / "Decision_Log.md").read_text(encoding="utf-8")
    backup = next((ws / ".personal-os" / "history").glob("update-*")) / "files"
    assert (backup / "tools" / "radar.py").read_bytes() == before["tools/radar.py"]
    # second run: nothing left to do
    after = snapshot(ws)
    code, out = update(src, ws, "--apply")
    assert code == 0 and "Nothing to do" in out and snapshot(ws) == after


def test_notes_are_never_touched(env):
    src, ws = env
    for rel in NOTES:
        append(ws / rel, "\nmy note\n")
    for rel in ("root/HANDOFF.md", "lane/courses/courses.md", "lane/inbox.md", "root/Weekly_Log.md"):
        append(src / "templates" / rel, "\ntemplate change\n")
    release(src)
    before = snapshot(ws)
    code, out = update(src, ws, "--apply", "--take-new", "all")
    assert code == 0, out
    after = snapshot(ws)
    assert all(after[rel] == before[rel] for rel in NOTES)
    assert not set(before) - set(after)  # nothing deleted


def test_edited_template_file_is_kept_until_take_new(env):
    src, ws = env
    append(ws / "tracks" / "data-science.yaml", "# mine\n")
    append(src / "tracks" / "data-science.yaml", "# theirs\n")
    release(src)
    code, out = update(src, ws, "--apply")
    assert code == 0 and "= tracks/data-science.yaml" in out
    assert "# mine" in (ws / "tracks" / "data-science.yaml").read_text(encoding="utf-8")
    saved = next((ws / ".personal-os" / "history").glob("update-*/new/tracks/data-science.yaml"))
    assert "# theirs" in saved.read_text(encoding="utf-8")
    code, out = update(src, ws, "--apply", "--take-new", "tracks/data-science.yaml")
    assert code == 0, out
    assert "# theirs" in (ws / "tracks" / "data-science.yaml").read_text(encoding="utf-8")
    backups = list((ws / ".personal-os" / "history").glob("update-*/files/tracks/data-science.yaml"))
    assert any("# mine" in b.read_text(encoding="utf-8") for b in backups)


def test_edits_to_instructions_are_merged_and_overlaps_kept(env):
    src, ws = env
    append(ws / "CLAUDE.md", "- always answer briefly\n")
    edit(src / "templates" / "root" / "CLAUDE.md", "## Start of every session", "## Start of each session")
    edit(ws / "models.md", "# ", "# My ")
    edit(src / "templates" / "root" / "models.md", "# ", "# Their ")
    release(src)
    code, out = update(src, ws, "--apply")
    assert code == 0 and "& CLAUDE.md" in out and "= models.md" in out, out
    claude = (ws / "CLAUDE.md").read_text(encoding="utf-8")
    assert "- always answer briefly" in claude and "## Start of each session" in claude
    models = (ws / "models.md").read_text(encoding="utf-8")
    assert "# My " in models and "<<<<" not in models


def test_custom_track_and_gitignore_lines_survive(env):
    src, ws = env
    own = (ws / "tracks" / "data-science.yaml").read_text(encoding="utf-8").replace(
        "id: data-science", "id: my-track", 1)
    (ws / "tracks" / "my-track.yaml").write_text(own, encoding="utf-8", newline="\n")
    edit(ws / "personal-os.yaml", "tracks: [data-science]", "tracks: [data-science, my-track]") \
        if "tracks: [data-science]" in (ws / "personal-os.yaml").read_text(encoding="utf-8") \
        else edit(ws / "personal-os.yaml", "  - data-science\n", "  - data-science\n  - my-track\n")
    append(ws / ".gitignore", "my-private-folder/\n")
    append(src / ".gitignore", "*.tmp\n")
    release(src)
    code, out = update(src, ws, "--apply")
    assert code == 0, out
    assert (ws / "tracks" / "my-track.yaml").read_text(encoding="utf-8") == own
    ignore = (ws / ".gitignore").read_text(encoding="utf-8")
    assert "*.tmp" in ignore and "my-private-folder/" in ignore
    assert ignore.count(setup_mod.GITIGNORE_START) == 1 and "\ninboxes/\n" in ignore


def test_new_version_that_breaks_the_workspace_changes_nothing(env):
    src, ws = env
    append(src / "templates" / "root" / "models.md", "{{ no_such_variable }}\n")
    release(src)
    before = snapshot(ws)
    code, out = update(src, ws, "--apply")
    assert code == 2 and "nothing was changed" in out and "no_such_variable" in out
    assert snapshot(ws) == before


def test_error_while_applying_restores_everything(env, monkeypatch, tmp_path):
    import datetime as dt

    import update as upd

    _, ws = env
    before = snapshot(ws)
    plan = upd.Plan(ws, "0.1.0", "9.0.0")
    plan.writes = {"tools/radar.py": b"# new\n", "tools/added.py": b"# new\n"}
    monkeypatch.setattr(upd, "_run_setup", lambda *a: subprocess.CompletedProcess(a, 1, "", "boom"))
    with pytest.raises(upd.UpdateError, match="boom"):
        upd.apply_plan(plan, dt.date(2026, 12, 9))
    after = {k: v for k, v in snapshot(ws).items() if not k.startswith(".personal-os/")}
    assert after == {k: v for k, v in before.items() if not k.startswith(".personal-os/")}


def test_without_history_differing_files_are_kept(env):
    src, ws = env
    shutil.move(src / ".git", src.parent / "elsewhere")
    append(src / "tools" / "radar.py", "# v2\n")
    code, out = update(src, ws, "--apply")
    assert code == 0 and "= tools/radar.py" in out and "git history" in out
    assert "# v2" not in (ws / "tools" / "radar.py").read_text(encoding="utf-8")


def test_windows_line_endings_are_not_edits(env):
    src, ws = env
    f = ws / "tools" / "radar.py"
    f.write_bytes(f.read_bytes().replace(b"\n", b"\r\n"))
    append(src / "tools" / "radar.py", "# v2\n")
    release(src)
    code, out = update(src, ws)
    assert code == 0 and "~ tools/radar.py" in out


def test_refusals(env, tmp_path):
    src, ws = env
    code, out = update(src, tmp_path)
    assert code == 2 and "not a personal-os workspace" in out
    code, out = update(ws, ws)
    assert code == 2 and "own copy" in out
    release(src, "0.0.1")
    code, out = update(src, ws)
    assert code == 2 and "newer than this template" in out
