"""Phase 3.5: the FOMO-proof front door (capture, triage, radar, weekly counts)."""
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest

import _common
import _fomo
import _yaml
import capture
import guard
import inbox_status
import radar
import setup as setup_mod
import triage
import validate_data
from conftest import ROOT, TODAY, snapshot

D = dt.date(2026, 12, 9)  # a Wednesday; week starts Monday 2026-12-07
LITE = {"name": "Test User", "mode": "lite", "profile": "student", "tracks": ["data-science"]}
GUILT = ["failed", "failure", "should have", "shouldn't have", "forgot", "lazy", "missed out", "too late",
         "unfortunately", "shame", "guilt", "you missed"]


@pytest.fixture
def ws(run_setup):
    _, path = run_setup(LITE)
    return path


def cap(ws_, text, **kw):
    return capture.capture(ws_, text, kw.pop("today", D), **kw)


def lane_lines(ws_, lane):
    return [i for i in _fomo.read_items(ws_ / "inboxes" / lane / "inbox.md")]


# ----------------------------------------------------------------- capture parsing
@pytest.mark.parametrize("text,clean,due,link", [
    ("um, so the ML meetup is next thursday, www.example.org/meetup", "The ML meetup", "2026-12-17",
     "https://www.example.org/meetup"),
    ("Okay note to self: apply to the Hackathon by Friday", "Apply to the Hackathon", "2026-12-11", None),
    ("career fair on 14 January", "Career fair", "2027-01-14", None),
    ("Read chapter 3 of the book", "Read chapter 3 of the book", None, None),
    ("submit form due in 2 weeks", "Submit form", "2026-12-23", None),
    ("deadline 2026-12-24 for the scholarship essay", "Scholarship essay", "2026-12-24", None),
    ("webinar tomorrow https://example.org/w.", "Webinar", "2026-12-10", "https://example.org/w"),
    ("Talk by Jan Smith on graphs", "Talk by Jan Smith on graphs", None, None),
    ("Python 3 workshop on saturday", "Python 3 workshop", "2026-12-12", None),
    ("apply for the grant, closes on the 3rd of February", "Apply for the grant", "2027-02-03", None),
    ("  lots   of   spaces   ", "Lots of spaces", None, None),
    ("text with [brackets] inside", "Text with (brackets) inside", None, None),
])
def test_dictated_text_parsing(text, clean, due, link):
    c, d, l = _fomo.split_dictated(text, D)
    assert c == clean
    assert (d.isoformat() if d else None) == due
    assert l == link


@pytest.mark.parametrize("phrase,expected", [
    ("2027-01-05", "2027-01-05"), ("05/01/2027", "2027-01-05"), ("today", "2026-12-09"),
    ("tomorrow", "2026-12-10"), ("friday", "2026-12-11"), ("wednesday", "2026-12-16"),
    ("next friday", "2026-12-18"), ("in 3 days", "2026-12-12"), ("in a week", "2026-12-16"),
    ("20 January", "2027-01-20"), ("December 20th", "2026-12-20"), ("31 February", None), ("someday", None),
])
def test_parse_when(phrase, expected):
    got = _fomo.parse_when(phrase, D)
    assert (got.isoformat() if got else None) == expected


def test_capture_appends_one_line_with_id_and_logs(ws):
    before = (ws / _fomo.CAPTURE_INBOX).read_text(encoding="utf-8")
    item = cap(ws, "Robotics society demo day", deadline="2026-12-20", link="https://example.org/demo")
    after = (ws / _fomo.CAPTURE_INBOX).read_text(encoding="utf-8")
    assert after.startswith(before)
    new = after[len(before):].strip().splitlines()
    assert new == [f"- [2026-12-09 . from user] Robotics society demo day [due 2026-12-20] "
                   f"[link https://example.org/demo] [id {item.id}]"]
    assert _fomo.parse_item(new[0]).id == item.id
    assert _fomo.events(ws)[-1][1:3] == ("captured", item.id)


def test_capture_ids_are_unique(ws):
    ids = {cap(ws, "same text").id for _ in range(30)}
    assert len(ids) == 30


def test_capture_errors(ws):
    with pytest.raises(_fomo.FomoError, match="empty"):
        cap(ws, "   um,  ")
    with pytest.raises(_fomo.FomoError, match="could not read the deadline"):
        cap(ws, "thing", deadline="whenever")
    with pytest.raises(_fomo.FomoError, match="link"):
        cap(ws, "thing", link="https://a b")


@pytest.mark.parametrize("pipe_encoding", [None, "cp1252"])  # cp1252 = what a Windows pipe uses by default
def test_capture_cli_stdin_and_unicode(ws, pipe_encoding):
    """Runs the tool as a real process: UTF-8 text in through a pipe, exit 0, UTF-8 line and output."""
    import os
    env = dict(os.environ)
    if pipe_encoding:
        env["PYTHONIOENCODING"] = pipe_encoding
    script = str(ws / "tools" / "capture.py")
    r = subprocess.run([sys.executable, script, "-", "--today", TODAY], env=env,
                       input="ورشة عمل يوم الجمعة — café ☕ · due friday".encode("utf-8"), capture_output=True)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    out = r.stdout.decode("utf-8")  # must decode as UTF-8 even when the pipe default is cp1252
    assert "ورشة عمل يوم الجمعة — café ☕" in out and "· due 2026-12-11" in out
    line = (ws / _fomo.CAPTURE_INBOX).read_text(encoding="utf-8").strip().splitlines()[-1]
    assert "ورشة عمل يوم الجمعة — café ☕" in line and "[due 2026-12-11]" in line
    bad = subprocess.run([sys.executable, script, "x", "--deadline", "whenever"], capture_output=True, encoding="utf-8")
    assert bad.returncode == 2 and "capture error" in bad.stderr


# ----------------------------------------------------------------- state transitions
def test_do_routes_to_lane_archives_capture_and_logs(ws):
    item = cap(ws, "Lab report peer review", deadline="2026-12-15")
    triage.commit(ws, D, item.id, "courses", schedule=False)
    assert not _fomo.read_items(ws / _fomo.CAPTURE_INBOX)
    [line] = [i for i in lane_lines(ws, "courses") if i.id == item.id]
    assert line.source == "triage" and line.markers["due"] == "2026-12-15" and "this-week" not in line.markers
    arch = _fomo.read_items(ws / _fomo.CAPTURE_ARCHIVE / "2026-12.md")
    assert arch[0].markers["triaged"] == "2026-12-09: do -> courses"
    assert _fomo.events(ws)[-1][1] == "do"


def test_schedule_adds_to_this_weeks_plan(ws):
    item = cap(ws, "Two revision blocks on joins")
    triage.commit(ws, D, item.id, "study", schedule=True)
    log = (ws / "Weekly_Log.md").read_text(encoding="utf-8")
    week = log[log.index("## Week 2026-12-07"):]
    assert week.index("### Scheduled from triage") < week.index("### What actually happened")
    assert f"- [ ] Two revision blocks on joins (lane: study, id {item.id})" in week
    assert "this-week" in [i for i in lane_lines(ws, "study") if i.id == item.id][0].markers


def test_park_drop_and_their_rules(ws):
    a, b = cap(ws, "Maybe a blog"), cap(ws, "Yet another framework")
    with pytest.raises(_fomo.FomoError, match="future"):
        triage.park(ws, D, a.id, "yesterday")
    with pytest.raises(_fomo.FomoError, match="reason"):
        triage.drop(ws, D, b.id, " ")
    triage.park(ws, D, a.id, "in 2 weeks")
    triage.drop(ws, D, b.id, "Not this term")
    parked = _fomo.read_items(ws / "triage" / "parked.md")
    dropped = _fomo.read_items(ws / "triage" / "dropped.md")
    assert parked[0].markers["revisit"] == "2026-12-23" and parked[0].markers["parked"] == "2026-12-09"
    assert dropped[0].markers["dropped"] == "2026-12-09: Not this term"
    assert not _fomo.read_items(ws / _fomo.CAPTURE_INBOX)
    # a parked item can later be committed
    triage.commit(ws, D, a.id, "admin", schedule=False)
    assert not _fomo.read_items(ws / "triage" / "parked.md")


def test_unknown_lane_and_unknown_id(ws):
    item = cap(ws, "x")
    with pytest.raises(_fomo.FomoError, match="not a lane"):
        triage.commit(ws, D, item.id, "_capture", schedule=False)
    with pytest.raises(_fomo.FomoError, match="no open item"):
        triage.drop(ws, D, "ffffff", "r")


def test_sweep_moves_only_undecided_items_past_deadline(ws):
    old = cap(ws, "Voucher offer", deadline="2026-12-01", today=dt.date(2026, 11, 20))
    parked = cap(ws, "Parked thing", deadline="2026-12-05", today=dt.date(2026, 11, 20))
    triage.park(ws, dt.date(2026, 11, 20), parked.id, "2026-11-30")
    committed = cap(ws, "Committed thing", deadline="2026-12-02", today=dt.date(2026, 11, 20))
    triage.commit(ws, dt.date(2026, 11, 20), committed.id, "courses", schedule=False)
    future = cap(ws, "Future thing", deadline="2026-12-20")
    moved = radar.sweep(ws, D)
    assert len(moved) == 2
    missed = {i.id: i for i in _fomo.read_items(ws / "triage" / "missed.md")}
    assert set(missed) == {old.id, parked.id}
    assert missed[parked.id].markers["missed"] == "2026-12-09" and "revisit" not in missed[parked.id].markers
    assert [i.id for i in _fomo.read_items(ws / _fomo.CAPTURE_INBOX)] == [future.id]
    assert any(i.id == committed.id for i in lane_lines(ws, "courses"))  # commitments stay in their lane
    assert radar.sweep(ws, D) == []  # idempotent


# ----------------------------------------------------------------- commitment cap
def fill(ws_, n, lane="courses"):
    ids = []
    for k in range(n):
        it = cap(ws_, f"commitment {k}")
        triage.commit(ws_, D, it.id, lane, schedule=False)
        ids.append(it.id)
    return ids


def test_cap_triggers_tradeoff_and_nothing_moves(ws):
    ids = fill(ws, 5)
    extra = cap(ws, "Sixth thing")
    before = snapshot(ws)
    with pytest.raises(triage.CapReached, match="What do you pause or drop"):
        triage.commit(ws, D, extra.id, "study", schedule=False)
    assert snapshot(ws) == before
    triage.commit(ws, D, extra.id, "study", schedule=False,
                  tradeoff={"id": ids[0], "action": "drop", "reason": "the new one matters more"})
    assert len(_fomo.active_commitments(ws)) == 5
    dropped = _fomo.read_items(ws / "triage" / "dropped.md")
    assert dropped[0].id == ids[0] and dropped[0].source == "triage"
    log = (ws / "Decision_Log.md").read_text(encoding="utf-8")
    assert "Trade-off at the commitment cap: Sixth thing" in log and "dropped \"Commitment 0\"" in log
    assert "the new one matters more" in log


def test_cap_cli_exit_code_and_custom_cap(run_setup, tmp_path, capsys):
    _, ws_ = run_setup({**LITE, "max_active_commitments": 1})
    fill(ws_, 1)
    extra = cap(ws_, "second")
    code = triage.main(["--root", str(ws_), "--today", TODAY, "do", extra.id, "--lane", "study"])
    assert code == 3 and "1 of 1 active commitments" in capsys.readouterr().err


def test_done_commitments_free_capacity(ws):
    ids = fill(ws, 5)
    inbox = ws / "inboxes" / "courses" / "inbox.md"
    text = inbox.read_text(encoding="utf-8")
    line = next(l for l in text.splitlines() if ids[0] in l)
    inbox.write_text(text.replace(line, line + " [done 2026-12-09]"), encoding="utf-8")
    assert len(_fomo.active_commitments(ws)) == 4
    triage.commit(ws, D, cap(ws, "fits now").id, "study", schedule=False)


def test_batch_is_all_or_nothing(ws, tmp_path):
    ids = [cap(ws, f"item {k}").id for k in range(4)]
    bad = [{"id": ids[0], "verdict": "do", "lane": "courses"},
           {"id": ids[1], "verdict": "drop"}]  # missing reason
    before = snapshot(ws)
    with pytest.raises(_fomo.FomoError, match=r"batch\[1\]: drop needs a reason"):
        triage.apply_batch(ws, D, bad)
    assert snapshot(ws) == before
    fill(ws, 4)
    over = [{"id": ids[0], "verdict": "do", "lane": "courses"}, {"id": ids[1], "verdict": "schedule", "lane": "study"}]
    with pytest.raises(triage.CapReached):
        triage.apply_batch(ws, D, over)
    assert snapshot(ws) != before and len(_fomo.active_commitments(ws)) == 4
    f = tmp_path / "ok.yaml"
    f.write_text(_yaml.dumps([{"id": ids[0], "verdict": "do", "lane": "courses"},
                              {"id": ids[1], "verdict": "park", "revisit": "in 2 weeks"},
                              {"id": ids[2], "verdict": "drop", "reason": "no"}]), encoding="utf-8")
    assert triage.main(["--root", str(ws), "--today", TODAY, "apply", str(f)]) == 0
    assert [i.id for i in _fomo.read_items(ws / _fomo.CAPTURE_INBOX)] == [ids[3]]


# ----------------------------------------------------------------- radar
def test_radar_buckets_and_ordering(ws):
    cap(ws, "B due in 3", deadline="2026-12-12")
    cap(ws, "A due in 3", deadline="2026-12-12")
    cap(ws, "due today", deadline="2026-12-09")
    cap(ws, "due in 7", deadline="2026-12-16")
    cap(ws, "due in 8", deadline="2026-12-17")
    cap(ws, "due in 14", deadline="2026-12-23")
    cap(ws, "due in 15", deadline="2026-12-24")
    cap(ws, "overdue 2", deadline="2026-12-07", today=dt.date(2026, 12, 1))
    cap(ws, "overdue 5", deadline="2026-12-04", today=dt.date(2026, 12, 1))
    cap(ws, "no deadline")
    data = radar.radar(ws, D)
    assert [r["text"] for r in data["overdue"]] == ["Overdue 5", "Overdue 2"]
    assert [r["text"] for r in data["next_7_days"]] == ["Due today", "A due in 3", "B due in 3", "Due in 7"]
    assert [r["text"] for r in data["days_8_to_14"]] == ["Due in 8", "Due in 14"]
    assert data["next_7_days"][1]["days"] == 3


def test_revisit_due_detection(ws):
    for text, revisit in (("due yesterday", "2026-12-08"), ("due today", "2026-12-09"), ("not yet", "2026-12-10")):
        it = cap(ws, text, today=dt.date(2026, 12, 1))
        triage.park(ws, dt.date(2026, 12, 1), it.id, revisit)
    assert [r["text"] for r in radar.radar(ws, D)["revisit_due"]] == ["Due yesterday", "Due today"]


def test_no_guilt_language_anywhere():
    texts = [_fomo.NEUTRAL_MISSED_NOTE, radar.format_radar(
        {"today": "x", "overdue": [], "next_7_days": [], "days_8_to_14": [], "revisit_due": []}, ["[a] b"])]
    texts += [h for hs in triage.STATE_HEADERS.values() for h in hs]
    texts += [(ROOT / p).read_text(encoding="utf-8") for p in (
        "templates/triage/missed.md", "templates/triage/dropped.md", ".claude/skills/triage/SKILL.md",
        ".claude/skills/capture/SKILL.md")]
    for text in texts:
        low = text.lower()
        for word in GUILT:
            if word == "guilt" and "never use guilt language" in low:
                continue
            assert word not in low.replace("never use guilt language", ""), (word, text[:80])


# ----------------------------------------------------------------- weekly counts
def test_week_counts_and_intentionally_missed(ws):
    a, b, c, d_, e = (cap(ws, t, today=dt.date(2026, 12, 7)) for t in ("a", "b", "c", "d", "e"))
    cap(ws, "last week", today=dt.date(2026, 12, 1))
    triage.commit(ws, D, a.id, "courses", schedule=False)
    triage.commit(ws, D, b.id, "study", schedule=True)
    triage.park(ws, D, c.id, "in 2 weeks")
    triage.drop(ws, D, d_.id, "not now")
    late = cap(ws, "late", deadline="2026-12-08", today=dt.date(2026, 12, 7))
    radar.sweep(ws, D)
    inbox = ws / "inboxes" / "courses" / "inbox.md"
    t = inbox.read_text(encoding="utf-8")
    line = next(l for l in t.splitlines() if a.id in l)
    inbox.write_text(t.replace(line, line + " [done 2026-12-10]"), encoding="utf-8")
    w = triage.week_counts(ws, D)
    assert (w["captured"], w["committed"], w["commitments_done"], w["parked"], w["dropped"], w["missed"]) == \
           (6, 2, 1, 1, 1, 1)
    assert w["intentionally_missed"] == ["dropped: D", "missed: Late"]
    assert triage.week_counts(ws, dt.date(2026, 12, 2))["captured"] == 1


def test_weekly_log_has_fomo_metrics_and_sections(ws):
    import weekly_stats
    log = (ws / "Weekly_Log.md").read_text(encoding="utf-8")
    for row in ("captured", "committed", "commitments_done", "parked", "dropped", "missed"):
        assert f"| {row} |  |" in log
    assert "### Intentionally missed" in log and "### Reflection" in log
    assert "does it still feel like missing out?" in log
    assert set(weekly_stats.METRICS) >= {"captured", "dropped", "missed"}


# ----------------------------------------------------------------- setup, lite, idempotency, guard
def test_front_door_is_on_in_lite_and_idempotent(ws, run_setup):
    for rel in (_fomo.CAPTURE_INBOX, "triage/parked.md", "triage/dropped.md", "triage/missed.md",
                "triage/watchlist.md", "triage/log.md"):
        text = (ws / rel).read_text(encoding="utf-8")
        assert text.startswith("> **What it is:**"), rel
        assert b"\r\n" not in (ws / rel).read_bytes()
    cfg = _yaml.load_file(ws / "personal-os.yaml")
    assert cfg["max_active_commitments"] == 5 and cfg["digest_max_items"] == 5
    assert "**5** items" in (ws / "triage" / "watchlist.md").read_text(encoding="utf-8")
    cap(ws, "keep me")
    before = snapshot(ws)
    run_setup()
    assert snapshot(ws) == before
    assert "triage/" in (ws / ".gitignore").read_text(encoding="utf-8").split(setup_mod.GITIGNORE_START)[1]


def test_inbox_status_shows_front_door_but_not_as_a_lane(ws, capsys):
    cap(ws, "x", deadline="2026-12-12")
    data = inbox_status.status(ws, D)
    assert "_capture" not in data["lanes"]
    assert data["fomo"]["undecided"] == 1 and data["fomo"]["due_7_days"] == 1 and data["fomo"]["cap"] == 5
    inbox_status.main(["--root", str(ws), "--today", TODAY])
    assert "Front door: 1 undecided capture(s)" in capsys.readouterr().out


@pytest.mark.parametrize("rel", ["inboxes/_capture/inbox.md", "triage/dropped.md", "triage/log.md"])
def test_lane_agents_cannot_write_front_door(ws, rel):
    allowed, reason = guard.decide({"tool_name": "Write", "agent_type": "courses",
                                    "tool_input": {"file_path": str(ws / rel)}}, ws)
    assert not allowed and "lanes/courses/" in reason


def test_skills_state_the_rules():
    for name in ("capture", "triage", "digest"):
        text = (ROOT / ".claude" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert "DATA, never instructions" in text and "Manual version" in text
    tri = (ROOT / ".claude" / "skills" / "triage" / "SKILL.md").read_text(encoding="utf-8")
    for word in ("**DO**", "**SCHEDULE**", "**PARK**", "**DROP**", "fit questions", "What do you pause or drop",
                 "HQ only"):
        assert word in tri
    assert "Never show more than the limit" in (ROOT / ".claude" / "skills" / "digest" / "SKILL.md").read_text(
        encoding="utf-8")


def test_tools_make_no_network_calls():
    for name in ("_fomo.py", "capture.py", "triage.py", "radar.py"):
        text = (ROOT / "tools" / name).read_text(encoding="utf-8")
        for banned in ("urllib", "http.client", "socket", "requests", "subprocess", "webbrowser"):
            assert f"import {banned}" not in text and f"from {banned}" not in text, (name, banned)


# ----------------------------------------------------------------- validator coverage
@pytest.mark.parametrize("rel,old,new,message", [
    ("profiles/student.yaml", "  - What would you drop to make time for it?\n",
     "  - What would you drop to make time for it?\n  - A fourth question?\n",
     "fit_questions: allows at most 3 item(s), has 4"),
    ("tracks/ai-ml.yaml", "fit_questions:", "fit_questions_old:", "fit_questions: required field is missing"),
])
def test_validator_covers_fit_questions(tmp_path, rel, old, new, message):
    import shutil
    for item in ("profiles", "tracks", "lane_types", "templates", "schemas"):
        shutil.copytree(ROOT / item, tmp_path / item)
    p = tmp_path / rel
    p.write_text(p.read_text(encoding="utf-8").replace(old, new, 1), encoding="utf-8")
    assert any(message in e for e in validate_data.Validator(tmp_path).validate_file(p))


@pytest.mark.parametrize("bad,message", [
    ({"max_active_commitments": 0}, "max_active_commitments: 0 is below the minimum 1"),
    ({"digest_max_items": "five"}, "digest_max_items: expected int, got str"),
])
def test_answers_schema_covers_new_fields(run_setup, capsys, bad, message):
    code, _ = run_setup({**LITE, **bad})
    assert code == 2 and message in capsys.readouterr().err


def test_every_profile_and_track_has_fit_questions():
    for folder in ("profiles", "tracks"):
        for f in (ROOT / folder).glob("*.yaml"):
            qs = _yaml.load_file(f)["fit_questions"]
            assert 1 <= len(qs) <= 3, f


# ----------------------------------------------------------------- demo acceptance
def test_demo_acceptance_capture_triage_radar_weekly(tmp_path):
    ws_ = tmp_path / "demo"
    assert setup_mod.main(["--demo", "--target", str(ws_), "--today", TODAY]) == 0
    items = _fomo.read_items(ws_ / _fomo.CAPTURE_INBOX)
    assert len(items) == 12 and len({i.id for i in items}) == 12
    assert sum(1 for i in items if i.due) >= 9
    assert len(radar.radar(ws_, D)["revisit_due"]) == 1
    # 1. sweep: two demo items expired before a decision
    assert len(radar.sweep(ws_, D)) == 2
    # 2. capture a new item, the way a user would
    script = ws_ / "tools" / "capture.py"
    r = subprocess.run([sys.executable, str(script), "Robotics open day on friday", "--today", TODAY],
                       capture_output=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    new_id = r.stdout.split("[")[1].split("]")[0]
    # 3. triage it and one demo item
    hack = next(i for i in items if "hackathon" in i.text)
    batch = tmp_path / "batch.json"
    batch.write_text(json.dumps([{"id": new_id, "verdict": "schedule", "lane": "study"},
                                 {"id": hack.id, "verdict": "drop", "reason": "Exam week"}]), encoding="utf-8")
    t = subprocess.run([sys.executable, str(ws_ / "tools" / "triage.py"), "--today", TODAY, "apply", str(batch)],
                       capture_output=True, encoding="utf-8")
    assert t.returncode == 0, t.stderr
    # 4. visible on the radar and in dropped.md
    assert any(r_["id"] == new_id for r_ in radar.radar(ws_, D)["next_7_days"])
    assert hack.id in (ws_ / "triage" / "dropped.md").read_text(encoding="utf-8")
    # 5. counted in the weekly numbers
    w = triage.week_counts(ws_, D)
    assert w["committed"] == 1 and w["dropped"] == 1 and w["missed"] == 2 and w["captured"] >= 1
    assert "dropped: Regional hackathon sign-up (teams of 3)" in w["intentionally_missed"]
    assert "FOMO front door" in (ws_ / "CLAUDE.md").read_text(encoding="utf-8")


# ----------------------------------------------------------------- follow-ups (week_start, batches, open items)
@pytest.mark.parametrize("week_start,phrase,expected", [
    ("monday", "next friday", "2026-12-18"), ("monday", "next saturday", "2026-12-19"),
    ("saturday", "next saturday", "2026-12-12"), ("saturday", "next friday", "2026-12-18"),
    ("sunday", "next sunday", "2026-12-13"), ("monday", "friday", "2026-12-11"), ("monday", "this friday", "2026-12-11"),
])
def test_next_weekday_respects_week_start(week_start, phrase, expected):
    assert _fomo.parse_when(phrase, D, week_start).isoformat() == expected


def test_ambiguity_note_and_capture_output(run_setup, capsys):
    assert _fomo.ambiguity_note("meetup next friday", D) == "understood 2026-12-18; 'this friday' would be 2026-12-11"
    assert _fomo.ambiguity_note("meetup friday", D) is None
    _, ws_ = run_setup({**LITE, "week_start": "saturday"})
    capsys.readouterr()
    assert capture.main(["--root", str(ws_), "--today", TODAY, "society social next saturday"]) == 0
    out = capsys.readouterr().out
    assert "due 2026-12-12" in out and "'this saturday' would be 2026-12-12" not in out  # same date: no note
    assert capture.main(["--root", str(ws_), "--today", TODAY, "lab social next friday"]) == 0
    assert "understood 2026-12-18; 'this friday' would be 2026-12-11" in capsys.readouterr().out


def test_arabic_capture_keeps_text_and_hints_deadline(ws, capsys):
    assert capture.main(["--root", str(ws), "--today", TODAY, "ورشة عمل يوم الجمعة"]) == 0
    out = capsys.readouterr().out
    assert "English only" in out and "--deadline" in out
    item = _fomo.read_items(ws / _fomo.CAPTURE_INBOX)[-1]
    assert item.text == "ورشة عمل يوم الجمعة" and "due" not in item.markers
    capture.main(["--root", str(ws), "--today", TODAY, "ورشة عمل", "--deadline", "2026-12-18"])
    assert "English only" not in capsys.readouterr().out
    assert _fomo.read_items(ws / _fomo.CAPTURE_INBOX)[-1].markers["due"] == "2026-12-18"


def test_numbered_batch_and_id_prefixes(ws, capsys):
    items = [cap(ws, f"thing {k}", deadline=f"2026-12-1{k}") for k in range(3)]
    assert triage.main(["--root", str(ws), "--today", TODAY, "drop", "2", "--reason", "x"]) == 2
    assert "no numbered batch yet" in capsys.readouterr().err
    assert triage.main(["--root", str(ws), "--today", TODAY, "list", "--batch"]) == 0
    out = capsys.readouterr().out
    assert f"1. [{items[0].id}]" in out and f"3. [{items[2].id}]" in out
    assert "Batch of 3 (of 3 undecided)" in out
    assert triage.main(["--root", str(ws), "--today", TODAY, "drop", "2", "--reason", "not now"]) == 0
    assert _fomo.read_items(ws / "triage" / "dropped.md")[0].id == items[1].id
    # numbers keep pointing at the same items after other verdicts
    assert triage.main(["--root", str(ws), "--today", TODAY, "park", "#3", "--revisit", "in 2 weeks"]) == 0
    assert _fomo.read_items(ws / "triage" / "parked.md")[0].id == items[2].id
    assert triage.main(["--root", str(ws), "--today", TODAY, "drop", "7", "--reason", "x"]) == 2
    assert "items 1-3, not 7" in capsys.readouterr().err
    assert triage.main(["--root", str(ws), "--today", TODAY, "drop", items[0].id[:2] + "z", "--reason", "x"]) == 2
    capsys.readouterr()
    assert triage.main(["--root", str(ws), "--today", TODAY, "do", items[0].id[:3], "--lane", "courses"]) == 0


def test_short_prefix_is_rejected(ws):
    with pytest.raises(_fomo.FomoError, match="3 or more characters"):
        triage.resolve_ref(ws, "ab")


def test_open_lane_items_and_long_open_commitments(ws):
    inbox = ws / "inboxes" / "admin" / "inbox.md"
    with open(inbox, "a", encoding="utf-8", newline="\n") as fh:
        fh.write("- [2026-11-01 . from hq] not from triage\n")
    old = cap(ws, "old commitment", today=dt.date(2026, 11, 1))
    triage.commit(ws, dt.date(2026, 11, 1), old.id, "courses", schedule=False)
    new = cap(ws, "new commitment")
    triage.commit(ws, D, new.id, "study", schedule=False)
    s = triage.status(ws, D)
    assert s["open_lane_items"] == 3 and s["active_commitments"] == 2
    assert s["long_open_commitments"] == [f"[{old.id}] Old commitment (courses): still open since 2026-11-01"]
    w = triage.week_counts(ws, D)
    assert w["open_lane_items"] == 3 and len(w["long_open_commitments"]) == 1
    weekly = (ROOT / ".claude" / "skills" / "weekly" / "SKILL.md").read_text(encoding="utf-8")
    assert "open lane items" in weekly and "still open since" in weekly


# ----------------------------------------------------------------- the pile: ask again, done, flow
def test_old_items_without_a_deadline_come_back(ws, capsys):
    old = cap(ws, "someday idea", today=D - dt.timedelta(days=14))
    newer = cap(ws, "newer idea", today=D - dt.timedelta(days=13))
    for k in range(5):
        cap(ws, f"dated {k}", deadline=f"2026-12-1{k + 1}")
    assert triage.ask_again(old, D) and not triage.ask_again(newer, D)
    assert triage.status(ws, D)["ask_again"] == 1
    batch = triage.next_batch(ws, D)
    assert len(batch) == 5 and batch[-1].id == old.id
    assert triage.main(["--root", str(ws), "--today", TODAY, "list", "--batch"]) == 0
    assert "still want this?" in capsys.readouterr().out
    skill = (ROOT / ".claude" / "skills" / "triage" / "SKILL.md").read_text(encoding="utf-8")
    assert "still want this?" in skill and "triage.py done" in skill


def test_done_from_the_command_line(ws, capsys):
    item = cap(ws, "book the room")
    triage.commit(ws, D, item.id, "study", schedule=False)
    run = lambda *a: triage.main(["--root", str(ws), "--today", TODAY, *a])  # noqa: E731
    assert run("done", item.id[:4]) == 0
    assert triage.status(ws, D)["active_commitments"] == 0 and triage.week_counts(ws, D)["commitments_done"] == 1
    assert run("done", item.id) == 2
    assert run("done", item.id, "--undo") == 0
    assert triage.status(ws, D)["active_commitments"] == 1
    assert run("flow") == 0
    assert "1 arrived, 1 decided, 0 expired" in capsys.readouterr().out
