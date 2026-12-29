#!/usr/bin/env python3
"""The personal-os web UI, served from this computer (standard library only).

    python tools/ui_server.py                      # open http://127.0.0.1:8765
    python tools/ui_server.py --port 9000
    python tools/ui_server.py --phone my-pc.tail1234.ts.net   # also from your phone, see docs/web-ui.md
    python tools/ui_server.py --forget-phones      # unpair every phone, then exit

What it does, and nothing else:
- Serves the page in ui/ and a JSON API under /api (listed in docs/web-ui.md), on 127.0.0.1 only.
- Every read and every change calls the same Python functions as the command-line tools
  (capture.py, triage.py, radar.py, inbox_status.py ...), so the rules (commitment cap,
  validation, logging) live in one place. It never writes notes on its own.
- Changes (POST) need the header X-Personal-OS-Token. The token is injected into the page
  it serves and changes every run.
- Refuses requests whose Host is not this machine (protects against DNS rebinding) and
  POSTs from origins it does not know.
- Phone access is off unless you pass --phone. Even then the server listens on this computer
  only: a private proxy (Tailscale) forwards to it, and a phone must be paired first (_phone.py).

It never sends, posts or deletes anything, makes no outbound network calls, and stores nothing
outside this folder. Stop it with Ctrl+C. Nobody needs this to use personal-os.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hmac
import json
import secrets
import sys
import threading
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
import _fomo  # noqa: E402
import _phone  # noqa: E402
import capture as capture_mod  # noqa: E402
import check_connectors  # noqa: E402
import inbox_status  # noqa: E402
import radar as radar_mod  # noqa: E402
import triage  # noqa: E402
import weekly_stats  # noqa: E402

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_BODY = 64 * 1024
TOKEN_HEADER = "X-Personal-OS-Token"
LET_GO_KINDS = ("parked", "dropped", "missed")
CSP = ("default-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self'; "
       "script-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
# Fixed on purpose: Windows can map .js to text/plain in its registry, which browsers then refuse to run.
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
         ".woff2": "font/woff2", ".webmanifest": "application/manifest+json", ".txt": "text/plain; charset=utf-8"}
PLACEHOLDER = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>personal-os</title></head><body>
<h1>personal-os local server is running</h1>
<p>The ui/ folder is missing from this workspace. Get it back with <code>/update-template</code>.
The JSON API still works, for example <a href="/api/triage/status">/api/triage/status</a>.</p></body></html>"""


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


# ----------------------------------------------------------------- shaping (stable JSON for the UI)
def item_json(it: _fomo.Item) -> dict:
    return {"id": it.id, "captured": it.date.isoformat(), "text": it.text,
            "due": it.markers.get("due") or None, "link": it.markers.get("link") or None}


def inbox_line_json(it: _fomo.Item, today: dt.date, stale_days: int) -> dict:
    done = it.markers.get("done") or None
    age = (today - it.date).days
    return {
        "id": it.id, "date": it.date.isoformat(), "from": it.source, "text": it.text,
        "due": it.markers.get("due") or None, "link": it.markers.get("link") or None,
        "done": done, "this_week": "this-week" in it.markers, "from_triage": it.source == "triage",
        "age_days": age, "stale": done is None and age > stale_days,
    }


def state_item_json(kind: str, it: _fomo.Item) -> dict:
    out = item_json(it)
    if kind == "parked":
        out.update(revisit=it.markers.get("revisit") or None, parked_on=it.markers.get("parked") or None)
    elif kind == "dropped":
        on, _, reason = (it.markers.get("dropped") or "").partition(":")
        out.update(dropped_on=on.strip() or None, reason=reason.strip() or None)
    else:
        out.update(missed_on=it.markers.get("missed") or None)
    return out


def lane_title(path: Path, lane: str) -> str:
    """The lane's name in the note language, from its inbox heading ("# Inbox: Study Plan & Exams")."""
    for raw in _common.read_text(path).splitlines():
        if raw.startswith("# "):
            return raw.partition(":")[2].strip() or lane
    return lane


def board(root: Path, today: dt.date, stale_days: int) -> dict:
    """Everything the main screens show, in one read."""
    s = _fomo.settings(root)

    def lines(path: Path, items: list[_fomo.Item]) -> list[dict]:
        return [{**inbox_line_json(i, today, stale_days), "key": triage.line_key(path, i)} for i in items]

    lanes = []
    for path in _fomo.lane_inbox_files(root):
        lanes.append({"id": path.parent.name, "title": lane_title(path, path.parent.name), "person": False,
                      "items": lines(path, _fomo.read_items(path))})
    for path in _fomo.person_inbox_files(root):  # people appear once there is something open with them
        items = [i for i in _fomo.read_items(path) if not i.done or i.markers["done"] == today.isoformat()]
        if items:
            lanes.append({"id": f"person:{path.parent.name}", "title": lane_title(path, path.parent.name),
                          "person": True, "items": lines(path, items)})
    undecided = [{**item_json(i), "age_days": (today - i.date).days, "ask_again": triage.ask_again(i, today)}
                 for i in triage.list_items(root, today)]
    cfg = _common.load_config(root)
    return {"today": today.isoformat(), "week_start": s["week_start"], "language": cfg.get("note_language") or "en",
            "main_goal": s["main_goal"], "status": triage.status(root, today), "lanes": lanes,
            "review_day": cfg.get("review_day") or None, "cap": s["cap"],
            "revisit": [state_item_json("parked", i) for i in _fomo.read_items(root / _fomo.STATE_FILES["parked"])],
            "undecided": undecided, "batch": [i.id for i in triage.next_batch(root, today, skip_expired=True)]}


def preview(root: Path, text: str, deadline: str | None, today: dt.date) -> dict:
    week_start = _fomo.settings(root)["week_start"]
    clean, due, link = _fomo.split_dictated(text or "", today, week_start)
    if deadline:
        due = _fomo.parse_when(deadline, today, week_start)
        if due is None:
            raise ApiError(400, "invalid", f"could not read the deadline '{deadline}'")
    note = None if deadline else _fomo.ambiguity_note(text or "", today, week_start)
    alternative = None
    if note:
        alternative = note.rsplit(" would be ", 1)[1].strip()
    return {"clean": clean, "due": due.isoformat() if due else None, "link": link,
            "ambiguity": note, "alternative_due": alternative,
            "needs_date_hint": due is None and _fomo.needs_date_hint(clean)}


# ----------------------------------------------------------------- the app (no HTTP details here)
class App:
    def __init__(self, root: Path, token: str, today: str | None = None, dev_origins: list[str] | None = None,
                 phone_host: str | None = None):
        self.phone_host = phone_host
        self.pairing = _phone.Pairing(root)
        self.root = root
        self.token = token
        self.fixed_today = today
        self.dev_origins = set(dev_origins or [])
        self.lock = threading.Lock()  # one change at a time

    def today(self) -> dt.date:
        return _common.today(self.fixed_today)

    def stale_days(self) -> int:
        return int(_common.load_config(self.root).get("stale_after_days") or 14)

    def lanes(self) -> list[str]:
        return [p.parent.name for p in _fomo.lane_inbox_files(self.root)]

    # -- reads
    def get(self, path: str, query: dict) -> object:
        today = self.today()
        q = lambda k, d=None: (query.get(k) or [d])[0]  # noqa: E731
        if path == "/api/board":
            return board(self.root, today, self.stale_days())
        if path == "/api/flow":
            return triage.flow(self.root, today, _int(q("weeks", "6"), "weeks", 1, 52))
        if path == "/api/config":
            return _common.load_config(self.root)
        if path == "/api/status":
            return inbox_status.status(self.root, today)
        if path == "/api/triage/status":
            return triage.status(self.root, today)
        if path == "/api/captures":
            items = triage.list_items(self.root, today)
            batch = q("batch")
            if batch is not None:
                items = triage.next_batch(self.root, today, _int(batch, "batch", 1, 99))
            return [item_json(i) for i in items]
        if path == "/api/fit":
            return triage.fit(self.root)
        if path == "/api/radar":
            return radar_mod.radar(self.root, today)
        if path == "/api/week":
            day = q("date")
            try:
                return triage.week_counts(self.root, _common.parse_date(day) if day else today)
            except ValueError:
                raise ApiError(400, "invalid", "date must be YYYY-MM-DD") from None
        if path == "/api/weekly-trend":
            log = self.root / "Weekly_Log.md"
            weeks = weekly_stats.parse_weeks(_common.read_text(log)) if log.exists() else []
            return weeks[-_int(q("weeks", "6"), "weeks", 1, 52):]
        if path == "/api/connectors":
            return check_connectors.report(self.root, include_off=q("all") in ("1", "true"))
        if path.startswith("/api/lanes/") and path.endswith("/inbox"):
            lane = path[len("/api/lanes/"):-len("/inbox")]
            if lane not in self.lanes():
                raise ApiError(404, "not_found", f"no lane '{lane}' in this workspace")
            sd = self.stale_days()
            items = _fomo.read_items(self.root / "inboxes" / lane / "inbox.md")
            return [inbox_line_json(i, today, sd) for i in items]
        if path.startswith("/api/let-go/"):
            kind = path[len("/api/let-go/"):]
            if kind not in LET_GO_KINDS:
                raise ApiError(404, "not_found", f"kind must be one of {', '.join(LET_GO_KINDS)}")
            items = _fomo.read_items(self.root / _fomo.STATE_FILES[kind])
            return [state_item_json(kind, i) for i in items]
        raise ApiError(404, "not_found", f"no endpoint {path}")

    # -- changes
    def post(self, path: str, body: dict) -> tuple[int, object]:
        today = self.today()
        with self.lock:
            if path == "/api/capture/preview":
                return 200, preview(self.root, _str(body, "text"), body.get("deadline"), today)
            if path == "/api/capture":
                text = _str(body, "text")
                try:
                    it = capture_mod.capture(self.root, text, today, body.get("deadline") or None,
                                             body.get("link") or None)
                except capture_mod.DigestLimit as exc:
                    raise ApiError(429, "digest_limit", str(exc)) from None
                except _fomo.FomoError as exc:
                    raise ApiError(400, "invalid", str(exc)) from None
                return 201, item_json(it)
            if path == "/api/triage/apply":
                batch = body.get("batch")
                if not isinstance(batch, list):
                    raise ApiError(400, "invalid", "body must be {\"batch\": [...]}")
                try:
                    return 200, {"results": triage.apply_batch(self.root, today, batch)}
                except triage.CapReached as exc:
                    active = [{"id": it.id, "lane": lane, "text": it.text}
                              for lane, it in _fomo.active_commitments(self.root)]
                    raise ApiError(409, "cap_reached", str(exc),
                                   {"cap": _fomo.settings(self.root)["cap"], "active": active}) from None
                except _fomo.FomoError as exc:
                    msg = str(exc)
                    if msg.startswith("no open item") or "is not a lane" in msg:
                        raise ApiError(404, "not_found", msg) from None
                    raise ApiError(400, "invalid", msg) from None
            if path == "/api/done":
                try:
                    it, key = triage.mark_done(self.root, today, _str(body, "key"), undo=body.get("undo") is True)
                except _fomo.FomoError as exc:
                    raise ApiError(404, "not_found", str(exc)) from None
                return 200, {"key": key, "text": it.text, "done": it.markers.get("done") or None}
            if path == "/api/radar/sweep":
                return 200, {"moved": radar_mod.sweep(self.root, today)}
        raise ApiError(404, "not_found", f"no endpoint {path}")


    # -- phones (only this computer may call this)
    def phone(self, action: str | None = None) -> dict:
        today = self.today()
        with self.lock:
            out: dict = {"on": bool(self.phone_host), "url": f"https://{self.phone_host}" if self.phone_host else None}
            if action == "code":
                if not self.phone_host:
                    raise ApiError(400, "invalid", "phone access is off; start the server with --phone")
                out["code"] = self.pairing.new_code()
            elif action == "forget":
                self.pairing.forget_all(today)
            out["paired"] = len(self.pairing.phones(today))
            return out

    def pair(self, code: str) -> str:
        with self.lock:
            key = self.pairing.redeem(code, self.today())
        if not key:
            raise ApiError(403, "bad_code", "that code is wrong or has expired; get a new one on your computer")
        return key


def _int(value, name: str, lo: int, hi: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ApiError(400, "invalid", f"{name} must be a number") from None
    if not lo <= n <= hi:
        raise ApiError(400, "invalid", f"{name} must be between {lo} and {hi}")
    return n


def _str(body: dict, key: str) -> str:
    value = body.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ApiError(400, "invalid", f"'{key}' is required")
    return value


# ----------------------------------------------------------------- HTTP
def make_handler(app: App, port_ref: dict):
    ui_dir = app.root / "ui"

    class Handler(BaseHTTPRequestHandler):
        server_version = "personal-os"
        sys_version = ""

        def log_message(self, fmt, *args):  # quiet by default: never print request bodies
            if app.fixed_today is None:
                sys.stderr.write(f"{self.command} {self.path.split('?')[0]} -> {args[1] if len(args) > 1 else ''}\n")

        # -- helpers
        def allowed_hosts(self) -> set[str]:
            port = port_ref["port"]
            return {f"127.0.0.1:{port}", f"localhost:{port}"}

        def own_origins(self) -> set[str]:
            if self.from_proxy():
                return {f"https://{app.phone_host}"}
            return {f"http://{h}" for h in self.allowed_hosts()} | app.dev_origins

        def from_proxy(self) -> bool:
            """Forwarded by a proxy, whatever Host it claims: a tailnet device can send any Host it likes,
            but Tailscale always adds its own X-Forwarded-Host."""
            return any(h.lower().startswith(("x-forwarded-", "tailscale-")) or h.lower() == "forwarded"
                       for h in self.headers.keys())

        def paired(self) -> bool:
            try:
                morsel = SimpleCookie(self.headers.get("Cookie", "")).get(_phone.COOKIE)
            except CookieError:
                return False
            return bool(morsel) and app.pairing.knows(morsel.value, app.today())

        def trusted(self) -> bool:
            return not self.from_proxy() or self.paired()

        def guard_paired(self) -> None:
            if not self.trusted():
                raise ApiError(401, "not_paired", "pair this phone first")

        def guard_local(self) -> None:
            if self.from_proxy():
                raise ApiError(403, "local_only", "do this on your computer")

        def send_json(self, status: int, data: object, cookie: str | None = None) -> None:
            body = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.cors_headers()
            self.end_headers()
            self.wfile.write(body)

        def send_error_json(self, err: ApiError) -> None:
            payload = {"error": {"code": err.code, "message": err.message}}
            if err.details:
                payload["error"]["details"] = err.details
            self.send_json(err.status, payload)

        def cors_headers(self) -> None:
            origin = self.headers.get("Origin")
            if origin and origin in app.dev_origins:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Headers", f"Content-Type, {TOKEN_HEADER}")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

        def guard_host(self) -> bool:
            if self.from_proxy():
                funnel = self.headers.get("Tailscale-Funnel-Request") is not None  # the open internet
                if not app.phone_host or funnel or self.headers.get("Host", "").lower() != app.phone_host:
                    self.send_error_json(ApiError(403, "bad_host", "phone access is off for this address"))
                    return False
            elif self.headers.get("Host", "") not in self.allowed_hosts():
                self.send_error_json(ApiError(403, "bad_host", "requests must use http://127.0.0.1 or localhost"))
                return False
            return True

        # -- verbs
        def do_OPTIONS(self):  # CORS preflight for the dev server only
            if not self.guard_host():
                return
            self.send_response(HTTPStatus.NO_CONTENT if self.headers.get("Origin") in app.dev_origins
                               else HTTPStatus.FORBIDDEN)
            self.cors_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            if not self.guard_host():
                return
            url = urlsplit(self.path)
            if url.path.startswith("/api/"):
                try:
                    self.guard_paired()
                    if url.path.rstrip("/") == "/api/phone":
                        self.guard_local()
                        return self.send_json(200, app.phone())
                    self.send_json(200, app.get(url.path.rstrip("/"), parse_qs(url.query)))
                except ApiError as err:
                    self.send_error_json(err)
                except Exception as exc:  # never leak a traceback to the page
                    self.send_error_json(ApiError(500, "server", f"unexpected error: {type(exc).__name__}"))
                return
            self.serve_static(url.path)

        def do_POST(self):
            if not self.guard_host():
                return
            url = urlsplit(self.path)
            try:
                origin = self.headers.get("Origin")
                if origin and origin not in self.own_origins():
                    raise ApiError(403, "bad_origin", "this origin may not change data")
                pairing = url.path == "/api/pair"
                if pairing and (not self.from_proxy() or not origin):
                    raise ApiError(403, "bad_origin", "open this page on the phone you want to pair")
                if not pairing:
                    self.guard_paired()
                given = self.headers.get(TOKEN_HEADER, "")
                if not pairing and not hmac.compare_digest(given.encode("utf-8"), app.token.encode("utf-8")):
                    raise ApiError(401, "bad_token", "missing or wrong token; reload the page from the server")
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 <= length <= MAX_BODY:
                    raise ApiError(413, "invalid", "request body too large")
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    body = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    raise ApiError(400, "invalid", "body must be JSON") from None
                if not isinstance(body, dict):
                    raise ApiError(400, "invalid", "body must be a JSON object")
                if pairing:
                    key = app.pair(_str(body, "code"))
                    return self.send_json(200, {"paired": True}, cookie=(
                        f"{_phone.COOKIE}={key}; Path=/; Max-Age={_phone.KEEP_DAYS * 86400}; "
                        "HttpOnly; Secure; SameSite=Lax"))
                if url.path in ("/api/phone/code", "/api/phone/forget"):
                    self.guard_local()
                    return self.send_json(200, app.phone(url.path.rsplit("/", 1)[1]))
                status, data = app.post(url.path.rstrip("/"), body)
                self.send_json(status, data)
            except ApiError as err:
                self.send_error_json(err)
            except Exception as exc:
                self.send_error_json(ApiError(500, "server", f"unexpected error: {type(exc).__name__}"))

        def serve_static(self, path: str) -> None:
            if not ui_dir.is_dir():
                return self.send_page(PLACEHOLDER.encode("utf-8"), "text/html; charset=utf-8")
            rel = path.lstrip("/") or "index.html"
            target = (ui_dir / rel).resolve()
            try:
                target.relative_to(ui_dir.resolve())
            except ValueError:
                return self.send_error_json(ApiError(404, "not_found", "not found"))
            if not target.is_file():
                target = ui_dir / "index.html"  # single-page app: unknown paths load the app
                if not target.is_file():
                    return self.send_error_json(ApiError(404, "not_found", "ui/index.html is missing"))
            data = target.read_bytes()
            ctype = TYPES.get(target.suffix.lower(), "application/octet-stream")
            if target.name == "index.html" and self.trusted():  # an unpaired phone gets the page, not the token
                meta = f'<meta name="personal-os-token" content="{app.token}">'.encode("utf-8")
                data = data.replace(b"<head>", b"<head>" + meta, 1)
            self.send_page(data, ctype)

        def send_page(self, data: bytes, ctype: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

    return Handler


def make_server(root: Path, port: int = DEFAULT_PORT, token: str | None = None, today: str | None = None,
                dev_origins: list[str] | None = None, phone_host: str | None = None) -> tuple[ThreadingHTTPServer, App]:
    if not (root / _common.CONFIG_NAME).exists():
        raise SystemExit(f"no personal-os.yaml in {root}: run setup.py first")
    app = App(root, token or secrets.token_urlsafe(24), today, dev_origins, phone_host)
    port_ref = {"port": port}
    httpd = ThreadingHTTPServer((HOST, port), make_handler(app, port_ref))
    port_ref["port"] = httpd.server_address[1]  # real port when 0 was asked
    return httpd, app


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--dev-origin", action="append", default=[],
                    help="allow a UI dev server, e.g. http://localhost:5173 (repeatable)")
    ap.add_argument("--phone", metavar="NAME", help="allow paired phones through Tailscale: this computer's private "
                                                    "name, e.g. my-pc.tail1234.ts.net")
    ap.add_argument("--forget-phones", action="store_true", help="unpair every phone, then exit")
    args = ap.parse_args(argv)
    _common.safe_stdout()
    if args.forget_phones:
        n = _phone.Pairing(args.root.resolve()).forget_all(_common.today(None))
        print(f"Unpaired {n} phone(s).")
        return 0
    try:
        phone_host = _phone.clean_host(args.phone) if args.phone else None
    except ValueError as exc:
        print(f"ui-server error: --phone: {exc}", file=sys.stderr)
        return 2
    for o in args.dev_origin:
        if not (o.startswith("http://localhost:") or o.startswith("http://127.0.0.1:")):
            print("ui-server error: --dev-origin must be http://localhost:<port> or http://127.0.0.1:<port>",
                  file=sys.stderr)
            return 2
    try:
        httpd, app = make_server(args.root.resolve(), args.port, dev_origins=args.dev_origin,
                                 phone_host=phone_host)
    except OSError as exc:
        print(f"ui-server error: cannot listen on {HOST}:{args.port} ({exc.strerror}). Try --port 0.", file=sys.stderr)
        return 2
    port = httpd.server_address[1]
    print(f"personal-os is open at http://{HOST}:{port}  (only this computer can reach it)")
    if args.dev_origin:
        print(f"token for changes (header {TOKEN_HEADER}): {app.token}")
    if phone_host:
        print(f"On your phone, open https://{phone_host}")
        print(f"Pairing code (works once, for 10 minutes): {app.pairing.new_code()}")
    print("Press Ctrl+C to stop.", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
