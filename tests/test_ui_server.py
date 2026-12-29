"""The local UI bridge (tools/ui_server.py): endpoints, contract shapes, errors and security."""
import http.client
import json
import threading

import pytest

import _fomo
import setup as setup_mod
import ui_server
from conftest import ROOT, TODAY, snapshot

TOKEN = "test-token-123"  # secrets-check: ignore (fake value used only in tests)


@pytest.fixture
def server(tmp_path):
    ws = tmp_path / "demo"
    assert setup_mod.main(["--demo", "--target", str(ws), "--today", TODAY]) == 0
    httpd, app = ui_server.make_server(ws, 0, token=TOKEN, today=TODAY,
                                       dev_origins=["http://localhost:5173"])
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port = httpd.server_address[1]

    def call(method, path, body=None, token=TOKEN, host=None, origin=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        headers = {"Host": host or f"127.0.0.1:{port}"}
        data = None
        if body is not None or raw is not None:
            data = raw if raw is not None else json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if token:
            headers["X-Personal-OS-Token"] = token
        if origin:
            headers["Origin"] = origin
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        payload = resp.read()
        conn.close()
        ctype = resp.getheader("Content-Type", "")
        parsed = json.loads(payload) if "json" in ctype else payload.decode("utf-8")
        return resp.status, parsed, resp

    call.ws, call.port = ws, port
    yield call
    httpd.shutdown()
    httpd.server_close()


# ----------------------------------------------------------------- reads match the CLI tools
def test_get_endpoints_match_the_tools(server):
    import inbox_status
    import radar
    import triage
    import datetime as dt
    ws, today = server.ws, dt.date.fromisoformat(TODAY)
    for path, expected in [
        ("/api/status", inbox_status.status(ws, today)),
        ("/api/triage/status", triage.status(ws, today)),
        ("/api/fit", triage.fit(ws)),
        ("/api/radar", radar.radar(ws, today)),
        ("/api/week", triage.week_counts(ws, today)),
    ]:
        status, data, _ = server("GET", path)
        assert status == 200, path
        assert data == json.loads(json.dumps(expected)), path


def test_captures_shape_and_batch(server):
    status, data, _ = server("GET", "/api/captures")
    assert status == 200 and len(data) == 12
    assert set(data[0]) == {"id", "captured", "text", "due", "link"}
    dues = [d["due"] or "9999" for d in data]
    assert dues == sorted(dues)  # oldest deadline first
    assert len(server("GET", "/api/captures?batch=5")[1]) == 5
    assert server("GET", "/api/captures?batch=0")[0] == 400


def test_lane_inbox_let_go_trend_connectors_config(server):
    status, lines, _ = server("GET", "/api/lanes/courses/inbox")
    assert status == 200 and lines
    assert set(lines[0]) == {"id", "date", "from", "text", "due", "link", "done", "this_week", "from_triage",
                             "age_days", "stale"}
    assert any(l["stale"] for l in lines) and any(l["done"] for l in lines)
    assert server("GET", "/api/lanes/nope/inbox")[0] == 404
    status, parked, _ = server("GET", "/api/let-go/parked")
    assert status == 200 and {"revisit", "parked_on"} <= set(parked[0])
    assert server("GET", "/api/let-go/everything")[0] == 404
    status, trend, _ = server("GET", "/api/weekly-trend?weeks=6")
    assert status == 200 and [w["reviewed"] for w in trend] == [True, True, True, False]
    assert len(server("GET", "/api/connectors?all=1")[1]) == 7
    assert server("GET", "/api/connectors")[1] == []
    assert server("GET", "/api/config")[1]["name"] == "Alex Demo"
    assert server("GET", "/api/nothing-here")[0] == 404


# ----------------------------------------------------------------- changes go through the tools
def test_capture_preview_writes_nothing(server):
    before = snapshot(server.ws)
    status, data, _ = server("POST", "/api/capture/preview",
                             {"text": "um, the robotics open day is next friday www.example.org/openday"})
    assert status == 200
    assert data == {"clean": "The robotics open day", "due": "2026-12-18", "link": "https://www.example.org/openday",
                    "ambiguity": "understood 2026-12-18; 'this friday' would be 2026-12-11",
                    "alternative_due": "2026-12-11", "needs_date_hint": False}
    assert server("POST", "/api/capture/preview", {"text": "ورشة عمل"})[1]["needs_date_hint"] is True
    assert snapshot(server.ws) == before


def test_capture_then_triage_then_let_go_and_week(server):
    status, item, _ = server("POST", "/api/capture", {"text": "Robotics open day on friday"})
    assert status == 201 and item["due"] == "2026-12-11" and item["text"] == "Robotics open day"
    assert any(i["id"] == item["id"] for i in server("GET", "/api/captures")[1])
    status, data, _ = server("POST", "/api/triage/apply",
                             {"batch": [{"id": item["id"], "verdict": "drop", "reason": "Exam week"}]})
    assert status == 200 and data["results"][0].startswith("DROP")
    dropped = server("GET", "/api/let-go/dropped")[1]
    assert dropped[0]["id"] == item["id"] and dropped[0]["reason"] == "Exam week"
    assert dropped[0]["dropped_on"] == TODAY
    week = server("GET", "/api/week")[1]
    assert week["dropped"] == 1 and "dropped: Robotics open day" in week["intentionally_missed"]


def test_validation_and_not_found_errors(server):
    first = server("GET", "/api/captures")[1][0]["id"]
    status, data, _ = server("POST", "/api/triage/apply", {"batch": [{"id": first, "verdict": "drop"}]})
    assert status == 400 and data["error"]["code"] == "invalid" and "batch[0]" in data["error"]["message"]
    status, data, _ = server("POST", "/api/triage/apply", {"batch": [{"id": "ffffff", "verdict": "drop", "reason": "x"}]})
    assert status == 404 and data["error"]["code"] == "not_found"
    assert server("POST", "/api/capture", {"text": "  "})[0] == 400
    assert server("POST", "/api/capture", {"text": "x", "deadline": "whenever"})[0] == 400
    assert server("POST", "/api/triage/apply", {"batch": "nope"})[0] == 400
    assert server("POST", "/api/capture", raw=b"{not json")[0] == 400


def test_cap_reached_returns_409_with_active_commitments(server):
    ids = [i["id"] for i in server("GET", "/api/captures")[1]]
    batch = [{"id": i, "verdict": "do", "lane": "study"} for i in ids[:5]]
    assert server("POST", "/api/triage/apply", {"batch": batch})[0] == 200
    before = snapshot(server.ws)
    status, data, _ = server("POST", "/api/triage/apply", {"batch": [{"id": ids[5], "verdict": "do", "lane": "study"}]})
    assert status == 409 and data["error"]["code"] == "cap_reached"
    assert data["error"]["details"]["cap"] == 5 and len(data["error"]["details"]["active"]) == 5
    assert set(data["error"]["details"]["active"][0]) == {"id", "lane", "text"}
    assert snapshot(server.ws) == before  # nothing written
    trade = data["error"]["details"]["active"][0]["id"]
    status, data, _ = server("POST", "/api/triage/apply", {"batch": [
        {"id": ids[5], "verdict": "do", "lane": "study",
         "tradeoff": {"id": trade, "action": "park", "revisit": "2027-01-09"}}]})
    assert status == 200
    assert "Trade-off at the commitment cap" in (server.ws / "Decision_Log.md").read_text(encoding="utf-8")


def test_sweep(server):
    status, data, _ = server("POST", "/api/radar/sweep", {})
    assert status == 200 and len(data["moved"]) == 2
    assert server("POST", "/api/radar/sweep", {})[1]["moved"] == []


# ----------------------------------------------------------------- security
def test_changes_need_the_token(server):
    before = snapshot(server.ws)
    for token in (None, "wrong-token"):
        status, data, _ = server("POST", "/api/capture", {"text": "sneaky"}, token=token)
        assert status == 401 and data["error"]["code"] == "bad_token"
    assert snapshot(server.ws) == before
    assert server("GET", "/api/status", token=None)[0] == 200  # reads need no token


def test_rejects_foreign_host_and_origin(server):
    assert server("GET", "/api/status", host="evil.example:80")[0] == 403  # DNS rebinding
    status, data, _ = server("POST", "/api/capture", {"text": "x"}, origin="http://evil.example")
    assert status == 403 and data["error"]["code"] == "bad_origin"
    status, _, resp = server("POST", "/api/capture/preview", {"text": "x"}, origin="http://localhost:5173")
    assert status == 200 and resp.getheader("Access-Control-Allow-Origin") == "http://localhost:5173"
    status, _, resp = server("GET", "/api/status", origin="http://evil.example")
    assert resp.getheader("Access-Control-Allow-Origin") is None
    assert server("OPTIONS", "/api/capture", origin="http://evil.example")[0] == 403
    assert server("OPTIONS", "/api/capture", origin="http://localhost:5173")[0] == 204


def test_static_placeholder_then_built_ui_with_token_and_no_traversal(server):
    import shutil
    shutil.rmtree(server.ws / "ui")  # a workspace without the page still answers
    status, page, resp = server("GET", "/")
    assert status == 200 and "local server is running" in page
    assert "default-src 'self'" in resp.getheader("Content-Security-Policy")
    dist = server.ws / "ui"
    dist.mkdir(parents=True, exist_ok=True)
    (dist / "index.html").write_text("<!doctype html><html><head><title>x</title></head><body>app</body></html>",
                                     encoding="utf-8")
    (dist / "app.js").write_text("console.log(1)", encoding="utf-8")
    status, page, _ = server("GET", "/")
    assert f'<meta name="personal-os-token" content="{TOKEN}">' in page
    assert server("GET", "/triage")[1] == page  # unknown paths load the app
    status, js, resp = server("GET", "/app.js")
    assert js == "console.log(1)" and "javascript" in resp.getheader("Content-Type")
    status, body, _ = server("GET", "/../../personal-os.yaml")
    assert "Alex Demo" not in str(body)
    status, body, _ = server("GET", "/%2e%2e/%2e%2e/personal-os.yaml")
    assert "Alex Demo" not in str(body)


def test_binds_to_loopback_only(server):
    import inspect
    assert ui_server.HOST == "127.0.0.1"
    assert '((HOST, port)' in inspect.getsource(ui_server.make_server)


def test_server_imports_no_outbound_network_modules():
    text = (ROOT / "tools" / "ui_server.py").read_text(encoding="utf-8")
    for banned in ("urllib.request", "http.client", "requests", "smtplib", "webbrowser", "subprocess", "ftplib"):
        assert f"import {banned}" not in text and f"from {banned}" not in text, banned


# ----------------------------------------------------------------- board, done, flow
def test_board_has_what_the_page_needs(server):
    status, b, _ = server("GET", "/api/board")
    assert status == 200 and b["today"] == TODAY and b["language"] == "en" and b["cap"] == 5
    assert [lane["title"] for lane in b["lanes"]] == ["Admin", "Courses & Assignments", "Study Plan & Exams"]
    assert all(i["key"] for lane in b["lanes"] for i in lane["items"])
    assert len(b["undecided"]) == 12
    by_id = {i["id"]: i for i in b["undecided"]}
    batch = [by_id[i] for i in b["batch"]]
    assert len(batch) == 5 and all(not i["due"] or i["due"] >= TODAY for i in batch)
    assert batch[-1]["ask_again"] and not batch[-1]["due"]  # one place is kept for the oldest item with no deadline


def test_done_and_undo_change_one_line_only(server):
    line = next(i for lane in server("GET", "/api/board")[1]["lanes"] for i in lane["items"] if not i["done"])
    before = snapshot(server.ws)
    status, done, _ = server("POST", "/api/done", {"key": line["key"]})
    assert status == 200 and done["done"] == TODAY and done["key"] != line["key"]
    assert server("POST", "/api/done", {"key": line["key"]})[0] == 404  # already done
    status, back, _ = server("POST", "/api/done", {"key": done["key"], "undo": True})
    assert status == 200 and back["key"] == line["key"] and back["done"] is None
    assert snapshot(server.ws) == before
    assert server("POST", "/api/done", {"key": "zz"})[0] == 404
    assert server("POST", "/api/done", {})[0] == 400


def test_flow_counts_each_item_once(server):
    ids = [i["id"] for i in server("GET", "/api/captures")[1]]
    server("POST", "/api/triage/apply", {"batch": [{"id": ids[3], "verdict": "park", "revisit": "in 2 weeks"}]})
    server("POST", "/api/triage/apply", {"batch": [{"id": ids[3], "verdict": "drop", "reason": "no"}]})
    status, rows, _ = server("GET", "/api/flow?weeks=3")
    assert status == 200 and len(rows) == 3
    assert set(rows[0]) == {"week_start", "arrived", "decided", "expired"}
    assert rows[-1]["decided"] == 1  # parked, then dropped: one decision about one item
    assert server("GET", "/api/flow?weeks=0")[0] == 400


# ----------------------------------------------------------------- the page itself
def test_page_ships_with_the_workspace_and_keeps_to_the_security_policy(server):
    import re
    status, page, resp = server("GET", "/")
    assert status == 200 and TOKEN in page and "unsafe" not in resp.getheader("Content-Security-Policy")
    assert " style=" not in page and "<style" not in page and not re.search(r"<script(?![^>]*src=)", page)
    for path in re.findall(r'(?:href|src)="(/[^"]+)"', page):
        status, _, resp = server("GET", path) if not path.endswith((".png", ".woff2")) else (200, None, None)
        assert status == 200 and (resp is None or "text/html" not in resp.getheader("Content-Type")), path
        assert (ROOT / "ui" / path[1:]).is_file(), path
    js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert banned not in js, f"{banned}: captured text must never be parsed as HTML"
    for f in (ROOT / "ui").rglob("*"):
        if f.suffix in (".js", ".css", ".html"):
            hosts = re.findall(r"https?://(?!www\.w3\.org)[\w.]+", f.read_text(encoding="utf-8"))
            if f.name == "app.js":  # one plain link, opened only when someone clicks it
                assert hosts.count("https://hozaifamoustafa.vercel.app") == 1
                hosts.remove("https://hozaifamoustafa.vercel.app")
            assert not hosts, f"{f.name} must not load anything from {hosts}"


def test_every_word_exists_in_both_languages():
    import re
    text = (ROOT / "ui" / "strings.js").read_text(encoding="utf-8")
    en, ar = text.split("\n  ar: {")
    pairs = [dict(re.findall(r'(\w+): "((?:[^"\\]|\\.)*)"', part)) for part in (en, ar)]
    assert pairs[0].keys() == pairs[1].keys()
    for key in pairs[0]:
        names = [set(re.findall(r"\{(\w+)\}", p[key])) for p in pairs]
        assert names[0] == names[1], key
    used = set(re.findall(r'\bt\("(\w+)"', (ROOT / "ui" / "app.js").read_text(encoding="utf-8")))
    assert used <= pairs[0].keys(), used - pairs[0].keys()


def test_the_questions_before_a_yes_are_translated():
    text = (ROOT / "ui" / "strings.js").read_text(encoding="utf-8")
    for profile in setup_mod.available("profiles"):
        for question in setup_mod.load_data("profiles", profile)["fit_questions"]:
            assert f'"{question}": "' in text, question


# ----------------------------------------------------------------- phones
PHONE = "my-pc.tail1234.ts.net"


@pytest.fixture
def phone(tmp_path):
    ws = tmp_path / "demo"
    assert setup_mod.main(["--demo", "--target", str(ws), "--today", TODAY]) == 0
    httpd, app = ui_server.make_server(ws, 0, token=TOKEN, today=TODAY, phone_host=PHONE)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]

    def call(method, path, body=None, cookie=None, proxied=True, **headers):
        """A request the way `tailscale serve` forwards it: its own X-Forwarded-Host, the caller's Host."""
        h = {"Host": PHONE, "X-Forwarded-Host": PHONE} if proxied else {"Host": f"127.0.0.1:{port}"}
        if method == "POST":
            h |= {"Origin": f"https://{PHONE}" if proxied else f"http://127.0.0.1:{port}", "X-Personal-OS-Token": TOKEN}
        if cookie:
            h["Cookie"] = cookie
        h |= {k.replace("_", "-"): v for k, v in headers.items()}
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request(method, path, body=json.dumps(body) if body is not None else None,
                     headers={k: v for k, v in h.items() if v is not None})
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8")
        conn.close()
        return resp.status, json.loads(raw) if "json" in resp.getheader("Content-Type", "") else raw, resp

    call.app, call.ws, call.port = app, ws, port
    yield call
    httpd.shutdown()
    httpd.server_close()


def pair(phone):
    code = phone("POST", "/api/phone/code", {}, proxied=False)[1]["code"]
    status, _, resp = phone("POST", "/api/pair", {"code": code}, X_Personal_OS_Token=None)
    assert status == 200
    return resp.getheader("Set-Cookie"), code


def test_unpaired_phone_sees_nothing_personal(phone):
    status, page, _ = phone("GET", "/")
    assert status == 200 and TOKEN not in page
    for path in ("/api/board", "/api/config", "/api/captures", "/api/lanes/courses/inbox", "/api/phone", "/api/nope"):
        status, data, _ = phone("GET", path)
        assert (status, data["error"]["code"]) == (401, "not_paired"), path
    # even with the right token, a change needs a paired phone
    assert phone("POST", "/api/capture", {"text": "x"})[0] == 401
    assert phone("GET", "/api/board", cookie="personal_os_phone=guess")[0] == 401


def test_pairing_works_once_and_can_be_undone(phone):
    cookie, code = pair(phone)
    assert all(part in cookie for part in ("HttpOnly", "Secure", "SameSite=Lax"))
    key = cookie.split(";")[0]
    assert TOKEN in phone("GET", "/", cookie=key)[1]
    assert phone("GET", "/api/board", cookie=key)[0] == 200
    assert phone("POST", "/api/capture", {"text": "from the phone"}, cookie=key)[0] == 201
    assert phone("POST", "/api/capture", {"text": "x"}, cookie=key, X_Personal_OS_Token="wrong")[0] == 401
    assert phone("POST", "/api/capture", {"text": "x"}, cookie=key, Origin="https://evil.example")[0] == 403
    assert phone("POST", "/api/pair", {"code": code})[0] == 403  # a code works once
    stored = (phone.ws / ".personal-os" / "phones.json").read_text(encoding="utf-8")
    assert key.split("=")[1] not in stored  # only a hash is kept
    # a phone cannot make codes or unpair others
    assert phone("POST", "/api/phone/code", {}, cookie=key)[1]["error"]["code"] == "local_only"
    assert phone("POST", "/api/phone/forget", {}, cookie=key)[0] == 403
    assert phone("POST", "/api/phone/forget", {}, proxied=False)[1]["paired"] == 0
    assert phone("GET", "/api/board", cookie=key)[0] == 401


def test_a_device_behind_the_proxy_cannot_pretend_to_be_this_computer(phone):
    for host in (f"127.0.0.1:{phone.port}", f"localhost:{phone.port}", "other.tail1234.ts.net"):
        status, page, _ = phone("GET", "/", Host=host)
        assert status == 403 and TOKEN not in str(page), host
        assert phone("GET", "/api/board", Host=host)[0] == 403
    # without proxy headers the phone name is not a way in either
    assert phone("GET", "/api/board", X_Forwarded_Host=None)[0] == 403
    # Tailscale Funnel is the open internet: refused even for a paired phone
    key = pair(phone)[0].split(";")[0]
    assert phone("GET", "/api/board", cookie=key, Tailscale_Funnel_Request="?1")[0] == 403


def test_phone_access_is_off_by_default(server):
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    conn.request("GET", "/", headers={"Host": PHONE, "X-Forwarded-Host": PHONE})
    assert conn.getresponse().status == 403
    conn.close()
    assert server("GET", "/api/phone")[1] == {"on": False, "url": None, "paired": 0}
    assert server("POST", "/api/phone/code", {})[0] == 400


def test_codes_expire_and_stop_after_wrong_tries(tmp_path):
    import datetime as dt
    import _phone
    now = [0.0]
    day = dt.date.fromisoformat(TODAY)
    p = _phone.Pairing(tmp_path, clock=lambda: now[0])
    assert p.redeem("", day) is None and p.redeem("AAAA-AAAA", day) is None  # no code yet
    code = p.new_code()
    now[0] = _phone.CODE_SECONDS + 1
    assert p.redeem(code, day) is None
    code = p.new_code()
    for _ in range(_phone.MAX_TRIES):
        assert p.redeem("wrong", day) is None
    assert p.redeem(code, day) is None
    key = p.redeem(p.new_code().lower().replace("-", " "), day)
    assert p.knows(key, day) and not p.knows(key, day + dt.timedelta(days=_phone.KEEP_DAYS))
    (tmp_path / _phone.STORE).write_text("{broken", encoding="utf-8")
    assert not p.knows(key, day)  # unreadable: nobody is paired


@pytest.mark.parametrize("value,expected", [
    ("https://My-PC.tail1234.ts.net/", PHONE), ("my-pc.tail1234.ts.net.", PHONE),
    ("localhost", None), ("192.168.1.5", None), ("http://x.ts.net", None), ("a b.ts.net", None), ("x.ts.net:443", None),
])
def test_phone_name_is_checked(value, expected):
    import _phone
    if expected:
        assert _phone.clean_host(value) == expected
    else:
        with pytest.raises(ValueError):
            _phone.clean_host(value)
