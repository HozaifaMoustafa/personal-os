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
    status, page, resp = server("GET", "/")
    assert status == 200 and "local server is running" in page
    assert "default-src 'self'" in resp.getheader("Content-Security-Policy")
    dist = server.ws / "ui" / "dist"
    dist.mkdir(parents=True)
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
