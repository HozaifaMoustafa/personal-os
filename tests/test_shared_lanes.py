import itertools
import shutil

import pytest

import _common
import _yaml
import setup as setup_mod
import switch_profile
import validate_data
from conftest import ROOT, TODAY, snapshot

SHARED = [s for s in setup_mod.available("lane_types") if setup_mod.load_data("lane_types", s)["shared"]]
MARK = "<!-- personal-os:record=applications"


def trackers(ws):
    """Active application trackers. lanes/_archived/ is reference-only and never active."""
    return sorted(p.relative_to(ws).as_posix() for p in (ws / "lanes").rglob("*.md")
                  if "_archived" not in p.parts
                  and p.read_text(encoding="utf-8").startswith("> ") and MARK in p.read_text(encoding="utf-8"))


def item_lines(ws):
    """Every inbox line in active inboxes and archives (not _to_delete)."""
    lines = []
    for f in (ws / "inboxes").rglob("*.md"):
        lines += [l for l in f.read_text(encoding="utf-8").splitlines() if _common.parse_inbox_line(l)]
    return lines


def test_three_shared_lanes_ship():
    assert SHARED == ["learning-log", "networking", "opportunities"]


@pytest.mark.parametrize("profile", setup_mod.available("profiles"))
@pytest.mark.parametrize("track", setup_mod.available("tracks"))
@pytest.mark.parametrize("shared", [list(c) for n in range(len(SHARED) + 1) for c in itertools.combinations(SHARED, n)],
                         ids=lambda c: "+".join(c) or "none")
def test_every_profile_track_shared_lane_combination(run_setup, profile, track, shared):
    code, ws = run_setup({"profile": profile, "tracks": [track], "mode": "full", "shared_lanes": shared})
    assert code == 0
    for lane in shared:
        assert (ws / "lanes" / lane / "README.md").is_file()
        assert (ws / ".claude" / "agents" / f"{lane}.md").is_file()
        assert (ws / "inboxes" / lane / "inbox.md").is_file()
    assert len(trackers(ws)) <= 1, trackers(ws)


def test_lane_cap_warning(run_setup, capsys, tmp_path):
    run_setup({"profile": "student", "mode": "full", "tracks": ["ai-ml"], "shared_lanes": SHARED})
    assert "warning: 7 lanes. More than 6" in capsys.readouterr().out
    capsys.readouterr()
    code, _ = run_setup({"profile": "student", "mode": "full", "tracks": ["ai-ml"],
                         "shared_lanes": ["opportunities", "networking"]}, target=tmp_path / "six")
    out = capsys.readouterr().out
    assert "More than 6" not in out


def test_student_opportunities_is_the_internship_tracker(run_setup):
    _, ws = run_setup({"profile": "student", "mode": "full", "tracks": ["software-engineering"],
                       "shared_lanes": ["opportunities"]})
    lane = ws / "lanes" / "opportunities"
    internships = (lane / "internships.md").read_text(encoding="utf-8")
    assert "type: internship, placement" in internships
    assert "| Company | Role | Source | Status | Next step | Date |" in internships
    assert not (lane / "leads.md").exists()
    assert "Default view: **Internships**" in (lane / "README.md").read_text(encoding="utf-8")
    for f in ("cv_versions.md", "outreach_drafts.md", "deadlines.md", "track_software-engineering.md"):
        assert (lane / f).is_file()
    assert trackers(ws) == ["lanes/opportunities/internships.md"]


def test_graduate_opportunities_holds_leads_and_hands_off_to_jobs(run_setup):
    _, ws = run_setup({"profile": "graduate", "mode": "full", "tracks": ["data-engineering"],
                       "shared_lanes": ["opportunities"]})
    lane = ws / "lanes" / "opportunities"
    assert (lane / "leads.md").is_file() and not (lane / "internships.md").exists()
    assert "Job Pipeline owns application records" in (lane / "leads.md").read_text(encoding="utf-8")
    agent = (ws / ".claude" / "agents" / "opportunities.md").read_text(encoding="utf-8")
    assert "propose a handoff to the jobs lane" in agent
    assert "Default view: **Full-time roles**" in (lane / "README.md").read_text(encoding="utf-8")
    assert trackers(ws) == ["lanes/jobs/applications.md"]


def test_networking_privacy_rules(run_setup):
    _, ws = run_setup({"profile": "graduate", "mode": "full", "tracks": ["ai-ml"], "shared_lanes": ["networking"]})
    agent = (ws / ".claude" / "agents" / "networking.md").read_text(encoding="utf-8")
    assert "Storing or guessing sensitive personal details" in agent and "Sending messages" in agent
    assert "No private details" in (ws / "lanes" / "networking" / "contacts.md").read_text(encoding="utf-8")


def test_add_lane(run_setup, capsys):
    _, ws = run_setup({"profile": "student", "mode": "lite", "tracks": ["data-science"]})
    before = snapshot(ws)
    code, _ = run_setup(None, "--add-lane", "learning-log")
    assert code == 0
    cfg = _yaml.load_file(ws / "personal-os.yaml")
    assert cfg["extra_lanes"] == ["learning-log"]
    assert (ws / "lanes" / "learning-log" / "log.md").is_file()
    assert "`.claude/agents/learning-log.md`" in (ws / "CLAUDE.md").read_text(encoding="utf-8")
    assert "added lanes: learning-log" in (ws / "Decision_Log.md").read_text(encoding="utf-8")
    after = snapshot(ws)
    assert {k for k in before if before[k] != after[k]} <= {"CLAUDE.md", "Decision_Log.md", "personal-os.yaml"}
    capsys.readouterr()
    assert run_setup(None, "--add-lane", "learning-log")[0] == 2
    assert "already in this workspace" in capsys.readouterr().err


def test_add_shared_lane_in_full_mode_goes_to_shared_lanes(run_setup):
    _, ws = run_setup({"profile": "graduate", "mode": "full", "tracks": ["ai-ml"]})
    run_setup(None, "--add-lane", "opportunities")
    cfg = _yaml.load_file(ws / "personal-os.yaml")
    assert cfg["shared_lanes"] == ["opportunities"] and not cfg.get("extra_lanes")
    assert (ws / "lanes" / "opportunities" / "leads.md").is_file()


def test_second_application_owner_is_refused(run_setup, capsys):
    run_setup({"profile": "student", "mode": "full", "tracks": ["ai-ml"], "shared_lanes": ["opportunities"]})
    capsys.readouterr()
    code, ws = run_setup(None, "--add-lane", "jobs")
    assert code == 2
    assert "two lanes would own application records (opportunities, jobs)" in capsys.readouterr().err
    assert not (ws / "lanes" / "jobs").exists()


def seed_inboxes(ws):
    for lane in [p.name for p in (ws / "inboxes").iterdir()]:
        with open(ws / "inboxes" / lane / "inbox.md", "a", encoding="utf-8", newline="\n") as fh:
            fh.write(f"- [2026-11-2{len(lane) % 9} . from hq] open item for {lane}\n")
            fh.write(f"- [2026-11-01 . from user] done item for {lane} [done 2026-12-01]\n")
        arch = ws / "inboxes" / lane / "archive" / "2026-10.md"
        arch.write_text(f"> archive\n\n- [2026-10-01 . from hq] archived item for {lane} [done 2026-10-05]\n",
                        encoding="utf-8")


@pytest.mark.parametrize("start,to,focus", [("student", "graduate", None), ("student", "graduate", "research"),
                                            ("graduate", "student", None), ("student", "working", None), ("graduate", "working", None),
                                            ("working", "student", None), ("working", "graduate", None)])
def test_switch_profile_keeps_every_line(run_setup, start, to, focus):
    _, ws = run_setup({"profile": start, "mode": "full", "tracks": ["data-science"],
                       "shared_lanes": ["opportunities", "learning-log"]})
    seed_inboxes(ws)
    before = sorted(item_lines(ws))
    plan_snapshot = snapshot(ws)
    assert switch_profile.main(["--root", str(ws), "--to", to] + (["--focus", focus] if focus else [])
                               + ["--today", TODAY]) == 0
    assert snapshot(ws) == plan_snapshot  # plan only: nothing written
    assert switch_profile.main(["--root", str(ws), "--to", to, "--apply", "--today", TODAY]
                               + (["--focus", focus] if focus else [])) == 0
    after = item_lines(ws)
    missing = [l for l in before if l not in after]
    assert missing == []
    cfg = _yaml.load_file(ws / "personal-os.yaml")
    assert cfg["profile"] == to
    expected = setup_mod.lanes_for(setup_mod.normalize(cfg)[0])
    assert sorted(p.name for p in (ws / "lanes").iterdir() if p.name != "_archived") == sorted(expected)
    assert len(trackers(ws)) == 1
    log = (ws / "Decision_Log.md").read_text(encoding="utf-8")
    assert f"Profile switched: {start} → {to}" in log
    archived = [p.name for p in (ws / "lanes" / "_archived").iterdir()]
    assert archived and all(m not in expected or m == "opportunities" for m in archived)
    assert not (ws / "_to_delete" / "lanes").exists()  # _to_delete is only for unwanted files
    for lane in archived:
        if lane != "opportunities":
            assert (ws / "lanes" / "_archived" / lane / "_agent.md").is_file()
            assert (ws / "lanes" / "_archived" / lane / "_inbox").is_dir()
            assert not (ws / ".claude" / "agents" / f"{lane}.md").exists()
    assert "lanes/_archived/" in (ws / ".gitignore").read_text(encoding="utf-8").split(setup_mod.GITIGNORE_START)[1]


def test_switch_profile_refuses_same_profile(run_setup, capsys):
    _, ws = run_setup({"profile": "student", "mode": "lite", "tracks": ["data-science"]})
    assert switch_profile.main(["--root", str(ws), "--to", "student"]) == 2
    assert "already uses the 'student' profile" in capsys.readouterr().err


def test_validator_requires_views_and_reachable_handoff(tmp_path):
    for item in ("profiles", "tracks", "lane_types", "templates", "schemas"):
        shutil.copytree(ROOT / item, tmp_path / item)
    p = tmp_path / "profiles" / "student.yaml"
    p.write_text(p.read_text(encoding="utf-8").replace("shared_lane_views:\n  opportunities: internships\n", ""),
                 encoding="utf-8")
    errs = validate_data.Validator(tmp_path).validate_file(p)
    assert any("missing a view for 'opportunities'" in e for e in errs)
    g = tmp_path / "profiles" / "graduate.yaml"
    g.write_text(g.read_text(encoding="utf-8").replace("lite_lanes: [jobs, research, admin]",
                                                       "lite_lanes: [portfolio, research, admin]"), encoding="utf-8")
    errs = validate_data.Validator(tmp_path).validate_file(g)
    assert any("hands off to 'jobs'" in e for e in errs)
