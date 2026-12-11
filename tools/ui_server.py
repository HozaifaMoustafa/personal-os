#!/usr/bin/env python3
"""Local bridge between an optional web UI and this workspace (standard library only).

    python tools/ui_server.py                      # http://127.0.0.1:8765
    python tools/ui_server.py --port 9000
    python tools/ui_server.py --dev-origin http://localhost:5173   # allow a Vite dev server

What it does, and nothing else:
- Serves a JSON API under /api (see docs in the UI Build Guide, chapter 8) on 127.0.0.1 only.
- Every read and every change calls the same Python functions as the command-line tools
  (capture.py, triage.py, radar.py, inbox_status.py ...), so the rules (commitment cap,
  validation, logging) live in one place. It never writes Markdown on its own.
- Changes (POST) need the header X-Personal-OS-Token. The token is printed at start and
  injected into the page it serves; it changes every run.
- Serves the built UI from ui/dist/ if present, otherwise a small placeholder page.
- Refuses requests whose Host is not this machine (protects against DNS rebinding) and
  POSTs from origins it does not know.

It never sends, posts or deletes anything, makes no outbound network calls, and stores
nothing outside the workspace files the tools already manage. Stop it with Ctrl+C.
Nobody needs this to use personal-os: it exists only for the optional UI.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hmac
import json
import mimetypes
import secrets
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
import _fomo  # noqa: E402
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
CSP = ("default-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
PLACEHOLDER = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>personal-os</title>
<style>body{font:16px/1.5 system-ui,sans-serif;max-width:40rem;margin:4rem auto;padding:0 1rem;color:#1d2433}
code{background:#f5f7fa;padding:0 .3em;border-radius:3px}</style></head><body>
<h1>personal-os local server is running</h1>
<p>The web UI is not built yet. The JSON API is available at <code>/api</code>, for example
<a href="/api/triage/status"><code>/api/triage/status</code></a>.</p>
<p>When a UI exists, build it into <code>ui/dist/</code> and reload this page.</p></body></html>"""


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
    def __init__(self, root: Path, token: str, today: str | None = None, dev_origins: list[str] | None = None):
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
                items = items[: _int(batch, "batch", 1, 99)]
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
            if path == "/api/radar/sweep":
                return 200, {"moved": radar_mod.sweep(self.root, today)}
        raise ApiError(404, "not_found", f"no endpoint {path}")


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
    ui_dir = app.root / "ui" / "dist"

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
            return {f"http://{h}" for h in self.allowed_hosts()} | app.dev_origins

        def send_json(self, status: int, data: object) -> None:
            body = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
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
            if self.headers.get("Host", "") not in self.allowed_hosts():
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
                given = self.headers.get(TOKEN_HEADER, "")
                if not given or not hmac.compare_digest(given, app.token):
                    raise ApiError(401, "bad_token", "missing or wrong token; reload the page from the server")
                length = int(self.headers.get("Content-Length") or 0)
                if length > MAX_BODY:
                    raise ApiError(413, "invalid", "request body too large")
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    body = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    raise ApiError(400, "invalid", "body must be JSON") from None
                if not isinstance(body, dict):
                    raise ApiError(400, "invalid", "body must be a JSON object")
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
                    return self.send_error_json(ApiError(404, "not_found", "ui/dist/index.html is missing"))
            data = target.read_bytes()
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if target.name == "index.html":
                meta = f'<meta name="personal-os-token" content="{app.token}">'.encode("utf-8")
                data = data.replace(b"<head>", b"<head>" + meta, 1)
                ctype = "text/html; charset=utf-8"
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
                dev_origins: list[str] | None = None) -> tuple[ThreadingHTTPServer, App]:
    if not (root / _common.CONFIG_NAME).exists():
        raise SystemExit(f"no personal-os.yaml in {root}: run setup.py first")
    app = App(root, token or secrets.token_urlsafe(24), today, dev_origins)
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
    args = ap.parse_args(argv)
    _common.safe_stdout()
    for o in args.dev_origin:
        if not (o.startswith("http://localhost:") or o.startswith("http://127.0.0.1:")):
            print("ui-server error: --dev-origin must be http://localhost:<port> or http://127.0.0.1:<port>",
                  file=sys.stderr)
            return 2
    try:
        httpd, app = make_server(args.root.resolve(), args.port, dev_origins=args.dev_origin)
    except OSError as exc:
        print(f"ui-server error: cannot listen on {HOST}:{args.port} ({exc.strerror}). Try --port 0.", file=sys.stderr)
        return 2
    port = httpd.server_address[1]
    print(f"personal-os local server: http://{HOST}:{port}  (only this computer can reach it)")
    print(f"token for changes (header {TOKEN_HEADER}): {app.token}")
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
