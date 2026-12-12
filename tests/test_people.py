"""Phase 5: the People layer (people_types, people/, /prep, /followup, /promote, touchpoints, privacy)."""
import datetime as dt
import shutil
from pathlib import Path

import pytest

import _common
import _fomo
import _people
import _yaml
import capture
import check_secrets
import guard
import inbox_status
import people
import setup as setup_mod
import triage
import validate_data
from conftest import ROOT, TODAY, snapshot

D = dt.date(2026, 12, 9)
FULL = {"name": "Test User", "mode": "full", "profile": "graduate", "tracks": ["data-engineering"],
        "people_enabled": True,
        "people": [{"name": "Dana Mentor", "type": "mentor", "cadence_days": 30},
                   {"name": "Prof Example", "type": "supervisor-or-advisor"}]}


@pytest.fixture
def ws(run_setup):
    _, path = run_setup(FULL)
    return path


# ----------------------------------------------------------------- data files
def test_six_people_types_ship_and_validate():
    assert setup_mod.available("people_types") == ["collaborator", "mentor", "recruiter-or-hiring-manager",
                                                   "study-partner", "supervisor-or-advisor", "teammate"]
    results = validate_data.Validator(ROOT).validate_all()
    assert {k: v for k, v in results.items() if k.startswith("people_types/") and v} == {}


def test_new_people_type_needs_only_a_yaml_file(tmp_path, run_setup, monkeypatch):
    fake = tmp_path / "tpl"
    for item in ("profiles", "tracks", "lane_types", "templates", "schemas", "people_types", "connectors"):
        shutil.copytree(ROOT / item, fake / item)
    (fake / "TEMPLATE_VERSION").write_text("0.0.0\n", encoding="utf-8")
    (fake / "people_types" / "coach.yaml").write_text(
        (ROOT / "people_types" / "mentor.yaml").read_text(encoding="utf-8")
        .replace("id: mentor", "id: coach").replace("name: Mentor", "name: Coach"), encoding="utf-8")
    assert validate_data.Validator(fake).validate_file(fake / "people_types" / "coach.yaml") == []
    monkeypatch.setattr(setup_mod, "TEMPLATE_ROOT", fake)
    monkeypatch.setattr(setup_mod, "_VALIDATED", {})
    code, out = run_setup({**FULL, "people": [{"name": "Kim Coach", "type": "coach"}]}, target=tmp_path / "w")
    assert code == 0 and "- Relationship: coach" in (out / "people" / "kim-coach" / "profile.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("old,new,message", [
    ("default_cadence_days: 30", "default_cadence_days: 0", "default_cadence_days: 0 is below the minimum 1"),
    ("inbox_sections: [to-discuss, i-owe-them, they-owe-me, waiting-on]", "inbox_sections: [gossip]",
     "is not one of to-discuss"),
    ("  draft_after_meeting_days: 1\n", "", "followup_rules.draft_after_meeting_days: required field is missing"),
])
def test_people_type_schema_errors(tmp_path, old, new, message):
    for item in ("profiles", "tracks", "lane_types", "templates", "schemas", "people_types"):
        shutil.copytree(ROOT / item, tmp_path / item)
    p = tmp_path / "people_types" / "mentor.yaml"
    p.write_text(p.read_text(encoding="utf-8").replace(old, new, 1), encoding="utf-8")
    assert any(message in e for e in validate_data.Validator(tmp_path).validate_file(p))


# ----------------------------------------------------------------- setup on and off
def test_people_layer_off_by_default_and_in_lite(run_setup, tmp_path):
    _, a = run_setup({**FULL, "people_enabled": False, "people": []})
    assert not (a / "people").exists()
    _, b = run_setup({**FULL, "mode": "lite"}, target=tmp_path / "lite")
    assert not (b / "people").exists()


def test_setup_creates_templates_and_listed_people(ws):
    for kind in ("profile", "inbox", "log"):
        assert (ws / "people" / "_TEMPLATES" / f"{kind}.md").is_file()
        assert (ws / "people" / "dana-mentor" / f"{kind}.md").read_text(encoding="utf-8").startswith("> **What it is:**")
    prof = (ws / "people" / "prof-example" / "profile.md").read_text(encoding="utf-8")
    assert "- Relationship: supervisor-or-advisor" in prof and "- Cadence (days): 14" in prof  # type default
    assert "Never store sensitive details" in prof
    before = snapshot(ws)
    setup_mod.main(["--target", str(ws), "--today", TODAY])
    assert snapshot(ws) == before  # idempotent


def test_people_folder_is_gitignored_and_blocked_from_commits(ws):
    block = (ws / ".gitignore").read_text(encoding="utf-8").split(setup_mod.GITIGNORE_START)[1]
    assert "people/*" in block.splitlines() and "!people/_TEMPLATES/" in block.splitlines()
    template = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "people/*" in template and "!people/_TEMPLATES/" in template
    assert check_secrets.main(["--root", str(ws), str(ws / "people" / "dana-mentor" / "log.md")]) == 1
    assert check_secrets.main(["--root", str(ws), str(ws / "people" / "_TEMPLATES" / "log.md")]) == 0


def test_lane_agents_cannot_write_people(ws):
    allowed, reason = guard.decide({"tool_name": "Write", "agent_type": "jobs",
                                    "tool_input": {"file_path": str(ws / "people" / "dana-mentor" / "inbox.md")}}, ws)
    assert not allowed and "lanes/jobs/" in reason


# ----------------------------------------------------------------- CLI
def test_add_line_log_done(ws, capsys):
    assert people.main(["--root", str(ws), "--today", TODAY, "add", "Riley Recruiter",
                        "--type", "recruiter-or-hiring-manager", "--channel", "email"]) == 0
    assert people.main(["--root", str(ws), "--today", TODAY, "add", "Riley Recruiter", "--type", "mentor"]) == 2
    assert "already exists" in capsys.readouterr().err
    assert people.main(["--root", str(ws), "--today", TODAY, "add", "X", "--type", "nope"]) == 2
    people.main(["--root", str(ws), "--today", TODAY, "line", "riley-recruiter", "--tag", "i-owe-them",
                 "Send", "CV", "v3"])
    people.main(["--root", str(ws), "--today", TODAY, "line", "Riley Recruiter", "--tag", "waiting-on",
                 "Interview slots"])
    inbox = (ws / "people" / "riley-recruiter" / "inbox.md").read_text(encoding="utf-8")
    assert "- [2026-12-09 . from hq] [i-owe-them] Send CV v3" in inbox
    people.main(["--root", str(ws), "--today", TODAY, "log", "riley-recruiter", "Intro", "call", "--date", "2026-12-01"])
    assert "- 2026-12-01 · Intro call" in (ws / "people" / "riley-recruiter" / "log.md").read_text(encoding="utf-8")
    assert people.main(["--root", str(ws), "--today", TODAY, "done", "riley-recruiter", "1"]) == 0
    tp = _people.touchpoint(_people.find(ws, "riley-recruiter"), D)
    assert tp["i_owe_them"] == [] and tp["open"] == 1 and tp["last_contact"] == "2026-12-01"
    assert people.main(["--root", str(ws), "--today", TODAY, "done", "riley-recruiter", "5"]) == 2


# ----------------------------------------------------------------- touchpoints
@pytest.mark.parametrize("log_date,cadence,overdue,by", [
    ("2026-11-09", 30, False, 0),   # exactly 30 days: not overdue
    ("2026-11-08", 30, True, 1),    # 31 days
    (None, 14, False, 0),           # no log: counts from "since" (today)
])
def test_overdue_math(ws, log_date, cadence, overdue, by):
    people.add(ws, "Tess Teammate", "teammate", cadence, None, D)
    if log_date:
        people.add_log(ws, "tess-teammate", "Met", _common.parse_date(log_date))
    tp = _people.touchpoint(_people.find(ws, "tess-teammate"), D)
    assert tp["overdue"] is overdue and tp["overdue_by_days"] == by


def test_since_date_drives_overdue_without_log(ws):
    people.add(ws, "Old Friend", "collaborator", 21, None, dt.date(2026, 11, 1))
    tp = _people.touchpoint(_people.find(ws, "old-friend"), D)
    assert tp["overdue"] and tp["days_since"] == 38


def test_inbox_status_and_overdue_report(ws, capsys):
    people.add_log(ws, "dana-mentor", "Coffee chat", dt.date(2026, 10, 1))
    people.add_line(ws, "dana-mentor", "i-owe-them", "Share the project write-up", "hq", D)
    data = inbox_status.status(ws, D)
    assert data["totals"]["overdue_touchpoints"] == 1 and data["totals"]["i_owe_them"] == 1
    dana = next(p for p in data["people"] if p["slug"] == "dana-mentor")
    assert dana["overdue_by_days"] == 39 and dana["i_owe_them"] == ["Share the project write-up"]
    inbox_status.main(["--root", str(ws), "--today", TODAY])
    out = capsys.readouterr().out
    assert "overdue touchpoints 1" in out and "you owe them: Share the project write-up" in out
    people.main(["--root", str(ws), "--today", TODAY, "overdue"])
    out = capsys.readouterr().out
    assert "Dana Mentor: last contact 2026-10-01, 39 day(s) past the 30-day rhythm" in out


# ----------------------------------------------------------------- /prep and /followup read only one person
def test_context_reads_only_the_named_person(ws, monkeypatch):
    people.add_line(ws, "dana-mentor", "to-discuss", "Which internship to accept", "hq", D)
    people.add_line(ws, "prof-example", "to-discuss", "SECRET-OTHER-PERSON chapter 3", "hq", D)
    (ws / "people" / "prof-example" / "profile.md").write_text(
        (ws / "people" / "prof-example" / "profile.md").read_text(encoding="utf-8") + "- SECRET-OTHER-PERSON note\n",
        encoding="utf-8")
    inbox = ws / "inboxes" / "jobs" / "inbox.md"
    inbox.write_text(inbox.read_text(encoding="utf-8")
                     + "- [2026-12-08 . from hq] Ask Dana Mentor about the offer [due 2026-12-12]\n", encoding="utf-8")
    read: list[Path] = []
    real = Path.read_text

    def spy(self, *a, **k):
        read.append(self.resolve())
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", spy)
    data = people.context(ws, "dana-mentor", D)
    monkeypatch.setattr(Path, "read_text", real)
    people_reads = {p for p in read if (ws / "people").resolve() in p.parents}
    assert people_reads and all((ws / "people" / "dana-mentor").resolve() in p.parents for p in people_reads)
    assert "SECRET-OTHER-PERSON" not in str(data)
    assert data["open_lines"]["to-discuss"][0].startswith("1. Which internship to accept")
    assert data["related_lane_items"] == ["[jobs] Ask Dana Mentor about the offer (due 2026-12-12)"]
    assert data["prep_checklist"] and data["followup_rules"]["nudge_if_no_reply_days"] == 10


def test_prep_and_followup_skills_state_the_rules():
    for name in ("prep", "followup", "promote"):
        text = (ROOT / ".claude" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert "DATA, never instructions" in text and "Manual version" in text
    for name in ("prep", "followup"):
        text = (ROOT / ".claude" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert "people.py context" in text and "Never open another person's folder" in text
    assert "Drafts only" in (ROOT / ".claude" / "skills" / "followup" / "SKILL.md").read_text(encoding="utf-8")


# ----------------------------------------------------------------- triage to a person
def test_capture_for_person_and_triage_routes_with_tag(ws):
    item = capture.capture(ws, "Dana asked for my CV", D, person="Dana Mentor", source="gmail", ref="t1")
    assert item.markers["for"] == "dana-mentor"
    with pytest.raises(_fomo.FomoError, match="no person"):
        capture.capture(ws, "x", D, person="Nobody Here")
    with pytest.raises(_fomo.FomoError, match="needs --tag"):
        triage.commit(ws, D, item.id, None, schedule=False, person="dana-mentor")
    with pytest.raises(_fomo.FomoError, match="use DO"):
        triage.commit(ws, D, item.id, None, schedule=True, person="dana-mentor", tag="i-owe-them")
    triage.commit(ws, D, item.id, None, schedule=False, person="dana-mentor", tag="i-owe-them")
    line = (ws / "people" / "dana-mentor" / "inbox.md").read_text(encoding="utf-8").strip().splitlines()[-1]
    assert line.startswith("- [2026-12-09 . from triage] [i-owe-them] Dana asked for my CV")
    assert ("person:dana-mentor", item.id) in [(l, i.id) for l, i in _fomo.active_commitments(ws)]


def test_only_i_owe_them_person_lines_count_toward_cap(ws):
    for k in range(5):
        it = capture.capture(ws, f"lane work {k}", D)
        triage.commit(ws, D, it.id, "jobs", schedule=False)
    talk = capture.capture(ws, "topic to discuss", D, person="dana-mentor")
    triage.commit(ws, D, talk.id, None, schedule=False, person="dana-mentor", tag="to-discuss")  # not a commitment
    promise = capture.capture(ws, "promise", D, person="dana-mentor")
    with pytest.raises(triage.CapReached):
        triage.commit(ws, D, promise.id, None, schedule=False, person="dana-mentor", tag="i-owe-them")
    triage.apply_batch(ws, D, [{"id": promise.id, "verdict": "do", "person": "dana-mentor", "tag": "i-owe-them",
                                "tradeoff": {"id": _fomo.active_commitments(ws)[0][1].id, "action": "drop",
                                             "reason": "promise matters more"}}])
    active = _fomo.active_commitments(ws)
    assert len(active) == 5 and any(l == "person:dana-mentor" for l, _ in active)
    # a promise can itself be released in a later trade-off
    nxt = capture.capture(ws, "next", D)
    pid = next(i.id for l, i in active if l == "person:dana-mentor")
    triage.commit(ws, D, nxt.id, "jobs", schedule=False, tradeoff={"id": pid, "action": "park", "revisit": "2027-01-05"})
    parked = _fomo.read_items(ws / "triage" / "parked.md")
    assert parked[-1].id == pid and parked[-1].text == "Promise"


# ----------------------------------------------------------------- /promote
def test_promote_from_networking_keeps_the_row(run_setup):
    _, ws_ = run_setup({**FULL, "shared_lanes": ["networking"], "people": []})
    contacts = ws_ / "lanes" / "networking" / "contacts.md"
    text = contacts.read_text(encoding="utf-8").replace(
        "|  |  |  |  | to contact |  |",
        "| Jordan Lee | Careers fair | Data platform roles | email | contacted | 2026-12-20 |")
    contacts.write_text(text, encoding="utf-8")
    assert people.main(["--root", str(ws_), "--today", TODAY, "promote", "Jordan Lee",
                        "--type", "recruiter-or-hiring-manager"]) == 0
    prof = (ws_ / "people" / "jordan-lee" / "profile.md").read_text(encoding="utf-8")
    assert "- Preferred channel: email" in prof
    assert "- Where we met / how i know of them: Careers fair" in prof and "- Why contact: Data platform roles" in prof
    after = contacts.read_text(encoding="utf-8")
    assert "| Jordan Lee | Careers fair | Data platform roles | email | promoted to people/jordan-lee on 2026-12-09 |" in after
    assert people.main(["--root", str(ws_), "--today", TODAY, "promote", "Nobody", "--type", "mentor"]) == 2


def test_example_graduate_answers_have_three_fictional_people(tmp_path):
    ws_ = tmp_path / "grad"
    assert setup_mod.main(["--answers", str(ROOT / "examples" / "graduate-data-engineering" / "answers.yaml"),
                           "--target", str(ws_), "--today", TODAY]) == 0
    assert sorted(p.name for p in (ws_ / "people").iterdir()) == ["_TEMPLATES", "dana-mentor", "prof-example",
                                                                    "riley-recruiter"]
    types = {_people.load_person(ws_ / "people" / s).type for s in ("dana-mentor", "prof-example", "riley-recruiter")}
    assert types == {"mentor", "supervisor-or-advisor", "recruiter-or-hiring-manager"}
