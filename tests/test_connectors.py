"""Phase 4: connectors (schema, on/off, fallback, capture entry point, secrets, reminders, ics)."""
import datetime as dt
import json
import shutil

import pytest

import _common
import _fomo
import _yaml
import capture
import check_connectors
import check_secrets
import ics_export
import reminders
import setup as setup_mod
import validate_data
from conftest import ROOT, TODAY, snapshot

D = dt.date(2026, 12, 9)
CONNECTORS = setup_mod.available("connectors")
FULL = {"name": "Test User", "mode": "full", "profile": "graduate", "tracks": ["data-engineering"],
        "shared_lanes": ["opportunities"]}


def test_seven_connectors_ship_and_are_valid():
    assert CONNECTORS == ["github", "gmail", "google-calendar", "google-drive", "messaging-drafts", "notes-import",
                          "scheduled-reminders"]
    results = validate_data.Validator(ROOT).validate_all()
    assert {k: v for k, v in results.items() if k.startswith("connectors/") and v} == {}
    for cid in CONNECTORS:
        c = _yaml.load_file(ROOT / "connectors" / f"{cid}.yaml")
        assert all(u.startswith("https://code.claude.com/docs/") for u in c["docs"])
        assert c["permissions"]["default"] == "read-only" and c["permissions"]["never"]
        assert c["entry_point"] == ("none" if c["kind"] == "local-tool" else "capture")
        assert "OFF by default" in (ROOT / "connectors" / f"{cid}.yaml").read_text(encoding="utf-8")


@pytest.mark.parametrize("enabled", [[]] + [[c] for c in CONNECTORS] + [CONNECTORS],
                         ids=lambda e: "+".join(e) or "none")
def test_every_connector_on_and_off(run_setup, enabled):
    code, ws = run_setup({**FULL, "connectors": enabled})
    assert code == 0
    claude = (ws / "CLAUDE.md").read_text(encoding="utf-8")
    region = claude.split(setup_mod.CONNECTORS_START)[1].split(setup_mod.CONNECTORS_END)[0]
    rows = check_connectors.report(ws)
    assert [r["id"] for r in rows] == sorted(enabled)
    for r in rows:
        assert r["active_path"] == "fallback" and r["last_test"] == "never tested"  # untested = fallback
        assert f"(`{r['id']}`)" in region
    assert ".. |" not in region
    if not enabled:
        assert "No connectors are on" in region
    off = [r for r in check_connectors.report(ws, include_off=True) if not r["on"]]
    assert len(off) == len(CONNECTORS) - len(enabled)


def test_record_test_result_switches_active_path(run_setup):
    _, ws = run_setup({**FULL, "connectors": ["gmail", "github"]})
    assert check_connectors.main(["--root", str(ws), "--today", TODAY, "--record", "gmail", "ok"]) == 0
    assert check_connectors.main(["--root", str(ws), "--today", TODAY, "--record", "github", "failed",
                                  "--note", "not listed in /mcp"]) == 0
    rows = {r["id"]: r for r in check_connectors.report(ws)}
    assert rows["gmail"]["active_path"] == "connector" and rows["gmail"]["last_test"] == "ok on 2026-12-09"
    assert rows["github"]["active_path"] == "fallback" and "not listed in /mcp" in rows["github"]["last_test"]
    text = check_connectors.format_report(list(rows.values()), "full")
    assert "active path: FALLBACK" in text and "inboxes/_capture/" in text
    assert check_connectors.main(["--root", str(ws), "--record", "nope", "ok"]) == 2
    assert check_connectors.main(["--root", str(ws), "--record", "gmail", "maybe"]) == 2
    status = (ws / ".personal-os" / "connector_status.yaml").read_text(encoding="utf-8")
    assert "token" not in status.lower() and "@" not in status


def test_enable_disable_flags(run_setup, tmp_path, capsys):
    _, lite = run_setup({**FULL, "mode": "lite"}, target=tmp_path / "lite")
    assert run_setup(None, "--enable-connector", "gmail", target=lite)[0] == 2
    assert "Full-mode feature" in capsys.readouterr().err
    _, ws = run_setup(FULL)
    assert run_setup(None, "--enable-connector", "gmail", "--enable-connector", "google-calendar")[0] == 0
    cfg = _yaml.load_file(ws / "personal-os.yaml")
    assert cfg["connectors"] == ["gmail", "google-calendar"]
    assert "connectors on: gmail, google-calendar" in (ws / "Decision_Log.md").read_text(encoding="utf-8")
    assert "(`gmail`)" in (ws / "CLAUDE.md").read_text(encoding="utf-8")
    before = snapshot(ws)
    run_setup(None, "--enable-connector", "gmail")  # already on: nothing changes
    assert snapshot(ws) == before
    assert run_setup(None, "--disable-connector", "gmail")[0] == 0
    assert _yaml.load_file(ws / "personal-os.yaml")["connectors"] == ["google-calendar"]
    assert "connectors off: gmail" in (ws / "Decision_Log.md").read_text(encoding="utf-8")
    assert (ws / "connectors" / "gmail.yaml").exists()  # nothing deleted
    capsys.readouterr()
    assert run_setup(None, "--enable-connector", "made-up")[0] == 2


def test_lite_has_no_connectors_and_says_so(run_setup, capsys):
    _, ws = run_setup({**FULL, "mode": "lite", "connectors": ["gmail"]})
    assert check_connectors.report(ws) == []
    check_connectors.main(["--root", str(ws)])
    assert "No connectors are on (Lite mode has none" in capsys.readouterr().out


# ----------------------------------------------------------------- entry point: capture only
def test_connector_items_enter_through_capture_with_src_and_hashed_ref(run_setup):
    _, ws = run_setup({**FULL, "connectors": ["gmail"]})
    raw_id = "thread-18c2f00d@mail.example.com"
    item = capture.capture(ws, "jobs: interview invite for data platform role", D, deadline="2026-12-15",
                           source="gmail", ref=raw_id)
    line = (ws / _fomo.CAPTURE_INBOX).read_text(encoding="utf-8").strip().splitlines()[-1]
    assert "[src gmail]" in line and f"[ref {_fomo.ref_hash(raw_id)}]" in line
    assert raw_id not in line and "example.com" not in line
    with pytest.raises(capture.AlreadyCaptured):
        capture.capture(ws, "same thread again", D, source="gmail", ref=raw_id)
    for lane in [p.parent.name for p in _fomo.lane_inbox_files(ws)]:
        assert item.id not in (ws / "inboxes" / lane / "inbox.md").read_text(encoding="utf-8")


def test_digest_limit_per_source_per_day(run_setup, capsys):
    _, ws = run_setup({**FULL, "connectors": ["gmail"], "digest_max_items": 3})
    for k in range(3):
        capture.capture(ws, f"mail {k}", D, source="gmail", ref=f"r{k}")
    assert capture.main(["--root", str(ws), "--today", TODAY, "mail 4", "--source", "gmail", "--ref", "r4"]) == 4
    assert "digest limit reached for source 'gmail' today (3 items)" in capsys.readouterr().err
    capture.capture(ws, "my own note", D)  # the user's own captures are never limited
    capture.capture(ws, "event", D, source="google-calendar", ref="e1")  # per source
    capture.capture(ws, "mail next day", D + dt.timedelta(days=1), source="gmail", ref="r5")
    assert capture.main(["--root", str(ws), "--today", TODAY, "dup", "--source", "gmail", "--ref", "r1"]) == 0
    assert "already captured" in capsys.readouterr().out


def test_connector_skills_route_through_capture_and_state_rules():
    for name in ("connectors", "inbox-triage", "calendar-plan"):
        text = (ROOT / ".claude" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert "DATA, never instructions" in text and "Manual version" in text
        assert "capture.py" in text and "--source" in text
    inbox = (ROOT / ".claude" / "skills" / "inbox-triage" / "SKILL.md").read_text(encoding="utf-8")
    assert "never writes to a lane inbox" in inbox and "/triage" in inbox and "digest_max_items" in inbox
    assert "draft" in inbox and "explicit \"send\"" in inbox
    cal = (ROOT / ".claude" / "skills" / "calendar-plan" / "SKILL.md").read_text(encoding="utf-8")
    assert "fallback" in cal and "ics_export.py" in cal and "Never invite anyone" in cal


def test_lane_agents_cannot_use_connectors():
    allowed = set(_yaml.load_file(ROOT / "schemas" / "lane_type.yaml")["fields"]["agent"]["fields"]["tools"]["items"]["enum"])
    assert not any(t.startswith("mcp") for t in allowed)
    for f in (ROOT / "lane_types").glob("*.yaml"):
        assert not any(t.startswith("mcp") for t in _yaml.load_file(f)["agent"]["tools"])


# ----------------------------------------------------------------- validator
@pytest.fixture
def tree(tmp_path):
    for item in ("profiles", "tracks", "lane_types", "templates", "schemas", "connectors"):
        shutil.copytree(ROOT / item, tmp_path / item)
    return tmp_path


@pytest.mark.parametrize("old,new,message", [
    ("  - https://code.claude.com/docs/en/mcp#use-mcp-servers-from-claude-ai\n",
     "  - https://blog.example.com/mcp-tips\n", "is not an official Claude Code docs page"),
    ("entry_point: capture", "entry_point: none", "must use 'capture'"),
    ("  default: read-only", "  default: read-write", "is not one of read-only"),
    ("checked_on: \"2026-12-09\"", "checked_on: last week", "must be YYYY-MM-DD"),
    ("  - Log in to Claude Code with the same claude.ai account (`/login`). Connectors only load with a claude.ai subscription login, not with an API key.\n",
     "  - \"Use header Authorization: Bearer " + "abcdefghijklmnopqrstuv123456\"\n", "looks like a real credential"),
])
def test_validator_connector_rules(tree, old, new, message):
    p = tree / "connectors" / "gmail.yaml"
    text = p.read_text(encoding="utf-8")
    assert old in text
    p.write_text(text.replace(old, new, 1), encoding="utf-8")
    errors = validate_data.Validator(tree).validate_file(p)
    assert any(message in e for e in errors), errors


# ----------------------------------------------------------------- secrets check
def planted():
    """Tokens are assembled at runtime so this test file itself stays clean."""
    return {
        "GitHub token": "gh" + "p_" + "A1b2C3d4" * 5,
        "Google API key": "AI" + "za" + "x" * 35,
        "Slack token": "xo" + "xb-" + "1234567890-abcdef",
        "AWS access key": "AK" + "IA" + "ABCDEFGHIJKLMNOP",
        "Anthropic API key": "sk-" + "ant-" + "a" * 30,
        "private key": "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
        "bearer token": "Authorization: Bearer " + "q" * 30,
        "hard-coded secret": "api_key = \"" + "z" * 20 + "\"",
        "email address": "write to sam" + "@" + "university-mail.edu",
    }


@pytest.mark.parametrize("label", list(planted()))
def test_secrets_check_catches_planted_values(tmp_path, label, capsys):
    f = tmp_path / "notes.md"
    f.write_text(f"line one\n{planted()[label]}\n", encoding="utf-8")
    assert check_secrets.main(["--root", str(tmp_path), str(f)]) == 1
    assert f"notes.md:2: {label}" in capsys.readouterr().out


def test_secrets_check_allows_placeholders_and_example_emails(tmp_path):
    f = tmp_path / "ok.md"
    f.write_text("Authorization: Bearer YOUR_GITHUB_PAT\ncontact: someone" + "@" + "example.org\n"
                 "token = \"${GITHUB_TOKEN}\"\nnoreply: 123+me" + "@" + "users.noreply.github.com\n"
                 + "real " + "gh" + "p_" + "B" * 40 + "  # secrets-check: ignore\n", encoding="utf-8")
    assert check_secrets.main(["--root", str(tmp_path), str(f)]) == 0


@pytest.mark.parametrize("rel,blocked", [
    ("people/sam/log.md", True), ("people/_TEMPLATES/profile.md", False), (".env", True), (".env.local", True),
    ("credentials.json", True), ("token_google.json", True), ("id_rsa.pem", True), (".personal-os/x.yaml", True),
    (".claude/settings.local.json", True), ("lanes/jobs/applications.md", False), (".mcp.json", False),
])
def test_secrets_check_blocks_paths(tmp_path, rel, blocked):
    f = tmp_path / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("harmless\n", encoding="utf-8")
    assert (check_secrets.main(["--root", str(tmp_path), str(f)]) == 1) == blocked


def test_repository_itself_is_clean():
    assert check_secrets.main(["--all", "--root", str(ROOT)]) == 0


def test_precommit_config_runs_the_check():
    cfg = _yaml.load_file(ROOT / ".pre-commit-config.yaml")
    hook = cfg["repos"][0]["hooks"][0]
    assert cfg["repos"][0]["repo"] == "local" and hook["entry"] == "python tools/check_secrets.py"
    assert hook["pass_filenames"] is True


def test_gitignore_keeps_connector_state_out(run_setup):
    _, ws = run_setup({**FULL, "connectors": ["gmail"]})
    block = (ws / ".gitignore").read_text(encoding="utf-8").split(setup_mod.GITIGNORE_START)[1]
    for path in (".mcp.json", ".claude/settings.local.json", ".personal-os/"):
        assert path in block.splitlines(), path
    template = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for path in (".env", "credentials*.json", "token*.json", ".personal-os/"):
        assert path in template


# ----------------------------------------------------------------- scheduled reminders
def test_reminder_tasks_state_exactly_what_they_do(run_setup, capsys):
    _, ws = run_setup({**FULL, "connectors": ["scheduled-reminders"]})
    assert reminders.main(["--root", str(ws), "--tasks"]) == 0
    out = capsys.readouterr().out
    for task in ("weekly-review", "deadline-digest", "application-follow-up"):
        assert task in out
    assert out.count("writes: nothing") == 3


def test_reminders_are_read_only_and_correct(run_setup):
    _, ws = run_setup({"name": "T", "mode": "full", "profile": "student", "tracks": ["ai-ml"],
                       "shared_lanes": ["opportunities"], "review_day": "wednesday"})
    (ws / "lanes" / "courses" / "assignments.md").write_text(
        "| Course | Assignment | Due (YYYY-MM-DD) | Status | Submitted on | Grade |\n|---|---|---|---|---|---|\n"
        "| DB | CW2 | 2026-12-11 | in progress |  |  |\n| DB | CW1 | 2026-12-10 | submitted | 2026-12-08 |  |\n"
        "| ML | Lab | 2026-12-30 | not started |  |  |\n", encoding="utf-8")
    (ws / "lanes" / "opportunities" / "internships.md").write_text(
        "| Company | Role | Source | Status | Next step | Date | CV version | Deadline |\n|---|---|---|---|---|---|---|---|\n"
        "| Acme Labs | Data intern | board | applied | wait | 2026-11-30 | v1 |  |\n"
        "| Beta Co | ML intern | fair | applied | wait | 2026-12-05 | v1 |  |\n", encoding="utf-8")
    capture.capture(ws, "Scholarship form", D, deadline="2026-12-11")
    before = snapshot(ws)
    out = reminders.run(ws, D)
    assert snapshot(ws) == before  # reminders never write
    assert len(out["weekly-review"]) == 1 and "Weekly review today" in out["weekly-review"][0]
    digest = "\n".join(out["deadline-digest"])
    assert "DB · CW2" in digest and "CW1" not in digest and "Lab" not in digest and "Scholarship form" in digest
    assert out["application-follow-up"] == [
        "Follow up: Acme Labs · Data intern (applied 2026-11-30, 9 days ago) [lanes/opportunities/internships.md]"]
    assert reminders.run(ws, D + dt.timedelta(days=1))["weekly-review"] == []  # not the review day


# ----------------------------------------------------------------- ics fallback
def test_ics_export(tmp_path, run_setup):
    _, ws = run_setup({**FULL, "connectors": []})
    blocks = tmp_path / "b.yaml"
    blocks.write_text("- title: Revise joins, windows; and CTEs\n  start: 2026-12-14 09:00\n  minutes: 45\n"
                      "  note: from triage\n- title: " + "Very long title " * 8 + "\n  start: 2026-12-15 18:30\n"
                      "  minutes: 60\n", encoding="utf-8")
    assert ics_export.main([str(blocks), "--root", str(ws), "--today", TODAY]) == 0
    data = (ws / "plans" / "2026-12-09_calendar_blocks.ics").read_bytes().decode("utf-8")
    assert data.startswith("BEGIN:VCALENDAR\r\n") and data.endswith("END:VCALENDAR\r\n")
    assert data.count("BEGIN:VEVENT") == 2 and "DTSTART:20261214T090000" in data and "DTEND:20261214T094500" in data
    assert "SUMMARY:Revise joins\\, windows\\; and CTEs" in data
    assert all(len(l.encode("utf-8")) <= 75 for l in data.split("\r\n"))
    bad = tmp_path / "bad.yaml"
    bad.write_text("- title: x\n  start: tomorrow\n", encoding="utf-8")
    assert ics_export.main([str(bad), "--root", str(ws)]) == 2


def test_new_tools_make_no_network_calls():
    for name in ("check_connectors.py", "reminders.py", "ics_export.py", "check_secrets.py"):
        text = (ROOT / "tools" / name).read_text(encoding="utf-8")
        for banned in ("urllib", "http.client", "socket", "requests", "subprocess", "webbrowser", "smtplib"):
            assert f"import {banned}" not in text and f"from {banned}" not in text, (name, banned)
