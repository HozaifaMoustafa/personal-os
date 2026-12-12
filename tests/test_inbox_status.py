import datetime as dt
import json

import _common
import inbox_status
import weekly_stats
import setup as setup_mod

TODAY = dt.date(2026, 12, 9)


def make_ws(tmp_path, lines_by_lane, stale_days=14):
    ws = tmp_path / "ws"
    (ws).mkdir()
    (ws / "personal-os.yaml").write_text(f"stale_after_days: {stale_days}\n", encoding="utf-8")
    for lane, lines in lines_by_lane.items():
        d = ws / "inboxes" / lane
        d.mkdir(parents=True)
        (d / "inbox.md").write_text("> brief\n\n# Inbox\n\n## Open lines\n" + "".join(l + "\n" for l in lines),
                                    encoding="utf-8")
    return ws


def test_parse_inbox_line_variants():
    item = _common.parse_inbox_line("- [2026-12-01 . from study] [i-owe-them] send notes [done 2026-12-05]")
    assert item.source == "study" and item.tag == "i-owe-them"
    assert item.done == dt.date(2026, 12, 5) and item.what == "[i-owe-them] send notes"
    assert _common.parse_inbox_line("- [2026-12-01 · from hq] middle dot ok").source == "hq"
    assert _common.parse_inbox_line("- [2026-13-01 . from hq] bad month") is None
    assert _common.parse_inbox_line("- no date here") is None
    assert _common.inbox_line(TODAY, "hq", "x") == "- [2026-12-09 . from hq] x"


def test_open_oldest_stale_and_malformed(tmp_path):
    ws = make_ws(tmp_path, {
        "courses": ["- [2026-11-24 . from hq] exactly 15 days old",
                    "- [2026-11-25 . from hq] exactly 14 days, not stale",
                    "- [2026-12-08 . from user] fresh",
                    "- [2026-11-01 . from hq] old but done [done 2026-12-01]",
                    "- forgot the format"],
        "admin": [],
    })
    data = inbox_status.status(ws, TODAY)
    c = data["lanes"]["courses"]
    assert c["open"] == 3 and c["oldest_date"] == "2026-11-24" and c["oldest_age_days"] == 15
    assert [s["what"] for s in c["stale"]] == ["exactly 15 days old"]
    assert c["done_waiting_archive"] == 1
    assert c["malformed"][0]["text"] == "- forgot the format"
    assert data["lanes"]["admin"]["open"] == 0
    assert data["totals"] == {"open": 3, "stale": 1, "oldest_open_days": 15,
                              "done_waiting_archive": 1, "malformed": 1,
                              "overdue_touchpoints": 0, "i_owe_them": 0}
    assert data["people"] == []


def test_stale_days_from_config_and_override(tmp_path):
    ws = make_ws(tmp_path, {"study": ["- [2026-12-01 . from hq] eight days"]}, stale_days=7)
    assert inbox_status.status(ws, TODAY)["totals"]["stale"] == 1
    assert inbox_status.status(ws, TODAY, stale_days=30)["totals"]["stale"] == 0


def test_archive_moves_done_lines_by_month_and_keeps_rest(tmp_path):
    ws = make_ws(tmp_path, {"courses": [
        "- [2026-11-01 . from hq] a [done 2026-11-30]",
        "- [2026-11-02 . from hq] b still open",
        "- [2026-11-03 . from hq] c [done 2026-12-02]",
    ]})
    moved = inbox_status.archive(ws)
    assert len(moved) == 2
    inbox = (ws / "inboxes" / "courses" / "inbox.md").read_text(encoding="utf-8")
    assert "b still open" in inbox and "[done" not in inbox and inbox.startswith("> brief")
    nov = (ws / "inboxes" / "courses" / "archive" / "2026-11.md").read_text(encoding="utf-8")
    dec = (ws / "inboxes" / "courses" / "archive" / "2026-12.md").read_text(encoding="utf-8")
    assert nov.startswith("> **What it is:**") and "] a [done 2026-11-30]" in nov
    assert "] c [done 2026-12-02]" in dec
    # second archive run appends without a second header and loses nothing
    p = ws / "inboxes" / "courses" / "inbox.md"
    p.write_text(p.read_text(encoding="utf-8") + "- [2026-11-05 . from hq] d [done 2026-11-29]\n", encoding="utf-8")
    inbox_status.archive(ws)
    nov = (ws / "inboxes" / "courses" / "archive" / "2026-11.md").read_text(encoding="utf-8")
    assert nov.count("> **What it is:**") == 1 and "] a [" in nov and "] d [" in nov


def test_cli_json_and_text(tmp_path, capsys):
    ws = make_ws(tmp_path, {"courses": ["- [2026-11-01 . from hq] very old"]})
    assert inbox_status.main(["--root", str(ws), "--today", "2026-12-09", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["lanes"]["courses"]["stale"][0]["age_days"] == 38
    inbox_status.main(["--root", str(ws), "--today", "2026-12-09"])
    out = capsys.readouterr().out
    assert "1 STALE" in out and "very old" in out


def test_no_inboxes_message(tmp_path, capsys):
    inbox_status.main(["--root", str(tmp_path), "--today", "2026-12-09"])
    assert "No inboxes found" in capsys.readouterr().out


def test_status_on_demo_workspace(tmp_path):
    ws = tmp_path / "demo"
    setup_mod.main(["--demo", "--target", str(ws), "--today", "2026-12-09"])
    data = inbox_status.status(ws, TODAY)
    assert data["totals"]["open"] == 5 and data["totals"]["stale"] == 2
    assert data["totals"]["done_waiting_archive"] == 1 and data["totals"]["malformed"] == 0


def test_weekly_stats_trend(tmp_path):
    ws = tmp_path / "demo"
    setup_mod.main(["--demo", "--target", str(ws), "--today", "2026-12-09"])
    weeks = weekly_stats.parse_weeks((ws / "Weekly_Log.md").read_text(encoding="utf-8"))
    assert [w["reviewed"] for w in weeks] == [True, True, True, False]
    assert weeks[1]["done"] == 1 and weeks[1]["planned"] == 3 and weeks[1]["carried_over"] == 2
    text = weekly_stats.format_trend(weeks)
    assert "not reviewed yet" in text and "Completion down: 100% → 67%" in text
