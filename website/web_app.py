"""The hosted personal-os: sign-in, then the same page and rules as on a computer. A WSGI app.

- Every request except the sign-in pages and the page's own files needs a session.
- The person comes from the session only. No address, field or header can name another workspace.
- Only invited email addresses get in, checked on every request: remove one and that person is out.
- Changes also need the site's own Origin and the token written into the page.
- Notes, addresses and sign-in codes are never written to the log.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import secrets
import sys
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs, urlsplit

import web_pages
import web_space
from web_login import LoginError
from web_pages import WORDS
from web_store import now

ui_server = web_space.ui_server
ApiError = ui_server.ApiError
SESSION_DAYS = 30
LOGIN_SECONDS = 600
READS = ("/api/board", "/api/flow", "/api/fit", "/api/week")
CHANGES = ("/api/capture", "/api/capture/preview", "/api/triage/apply", "/api/done", "/api/radar/sweep")


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class Site:
    def __init__(self, store, login, origin: str, invited, clock=now):
        self.store, self.login, self.clock = store, login, clock
        self.origin = origin.rstrip("/")
        self.host = urlsplit(self.origin).netloc
        self.invited = {e.strip().lower() for e in invited if e.strip()}
        self.secure = self.origin.startswith("https://")
        prefix = "__Host-" if self.secure else ""  # browsers accept that prefix over https only
        self.session_cookie, self.login_cookie = f"{prefix}pos_session", f"{prefix}pos_login"
        folder = web_space.ROOT / "ui"  # read once: a request can only ever name one of these files
        self.files = {"/" + p.relative_to(folder).as_posix(): (p.read_bytes(), ui_server.TYPES[p.suffix])
                      for p in folder.rglob("*") if p.is_file() and p.suffix in ui_server.TYPES}
        self.files["/site.css"] = ((web_space.ROOT / "website" / "site.css").read_bytes(), ui_server.TYPES[".css"])

    # ------------------------------------------------------------- WSGI
    def __call__(self, environ, start_response):
        request = Request(environ)
        try:
            status, headers, body = self.answer(request)
        except ApiError as err:
            status, headers, body = self.error(err)
        except Exception as exc:  # the type only: a message could hold someone's notes
            print(f"error {request.method} {request.path}: {type(exc).__name__}", file=sys.stderr)
            status, headers, body = self.error(ApiError(500, "server", "something went wrong"))
        headers = [("Content-Length", str(len(body))), ("X-Content-Type-Options", "nosniff"),
                   # not "no-referrer": browsers then send "Origin: null" with the sign-out form
                   ("Referrer-Policy", "same-origin"), ("Content-Security-Policy", ui_server.CSP), *headers]
        if self.secure:
            headers.append(("Strict-Transport-Security", "max-age=31536000"))
        if not any(name == "Cache-Control" for name, _ in headers):
            headers.append(("Cache-Control", "no-store"))
        start_response(f"{status} {HTTPStatus(status).phrase}", headers)
        return [b"" if request.method == "HEAD" else body]

    def answer(self, r: "Request"):
        if r.host != self.host:
            raise ApiError(403, "bad_host", "wrong address")
        if r.method == "POST":
            if r.origin != self.origin:
                raise ApiError(403, "bad_origin", "this origin may not change data")
            if r.path == "/signout":
                return self.sign_out(r)
            if r.path == "/start":
                return self.start(r)
            if r.path == "/account/delete":
                return self.delete(r)
            return self.change(r)
        if r.method not in ("GET", "HEAD"):
            raise ApiError(405, "invalid", "method not allowed")
        if r.path.startswith("/api/"):
            return self.read(r)
        if r.path == "/signin":
            return self.sign_in_page(r)
        if r.path == "/login/google":
            url, kept = self.login.start()
            return self.go(url, [self.cookie(self.login_cookie, kept, LOGIN_SECONDS)])
        if r.path == "/login/callback":
            return self.callback(r)
        if r.path in self.files and r.path != "/index.html":
            body, kind = self.files[r.path]
            return 200, [("Content-Type", kind), ("Cache-Control", "no-cache")], body
        who = self.who(r)
        if not who:
            return self.go("/signin")
        if r.path not in ("/", "/index.html", "/start", "/account", "/account/download", "/account/delete"):
            raise ApiError(404, "not_found", "not found")
        found = self.store.load(who["person"])
        if r.path == "/start":
            return self.start_page(r, found) if not found or web_space.is_demo(found[1]) else self.go("/")
        if not found:
            return self.go("/start")
        if r.path == "/account":
            return self.page(r, "account", web_pages.account(self.lang(r), who["email"], web_space.is_demo(found[1])))
        if r.path == "/account/delete":
            return self.page(r, "delete", web_pages.delete(self.lang(r), self.token(r)))
        if r.path == "/account/download":
            name = f"personal-os-{self.clock().date().isoformat()}.zip"
            return 200, [("Content-Type", "application/zip"),
                         ("Content-Disposition", f'attachment; filename="{name}"')], web_space.as_zip(found[1])
        body, kind = self.files["/index.html"]
        meta = f'<meta name="personal-os-token" content="{self.token(r)}"><meta name="personal-os-site" content="1">'
        return 200, [("Content-Type", kind)], body.replace(b"<head>", b"<head>" + meta.encode("ascii"), 1)

    # ------------------------------------------------------------- who is asking
    def who(self, r: "Request") -> dict | None:
        key = r.cookies.get(self.session_cookie)
        found = self.store.session(_digest(key)) if key else None
        return found if found and found["email"] in self.invited else None

    def token(self, r: "Request") -> str:
        return _digest("page:" + r.cookies[self.session_cookie])

    def check_token(self, r: "Request", given: str) -> None:
        if not hmac.compare_digest(given.encode("utf-8"), self.token(r).encode("ascii")):
            raise ApiError(401, "bad_token", "reload the page")

    def need(self, r: "Request") -> dict:
        who = self.who(r)
        if not who:
            raise ApiError(401, "signed_out", "sign in first")
        return who

    def today(self, r: "Request") -> dt.date:
        """The person's own date, when their device says so and it is possible somewhere on Earth."""
        utc = self.clock().date()
        try:
            day = dt.date.fromisoformat(r.header("X-Personal-OS-Day"))
        except ValueError:
            return utc
        return day if abs((day - utc).days) <= 1 else utc

    # ------------------------------------------------------------- the normal API, on one's own workspace
    def read(self, r: "Request"):
        who = self.need(r)
        path = r.path.rstrip("/")
        if path not in READS and not path.startswith("/api/let-go/"):
            raise ApiError(404, "not_found", "no such endpoint")
        return self.json(200, web_space.run(self.store, who["person"], self.today(r), lambda app: app.get(path, r.query)))

    def change(self, r: "Request"):
        who = self.need(r)
        self.check_token(r, r.header(ui_server.TOKEN_HEADER))
        path = r.path.rstrip("/")
        if path not in CHANGES:
            raise ApiError(404, "not_found", "no such endpoint")
        body = r.json()
        return self.json(*web_space.run(self.store, who["person"], self.today(r), lambda app: app.post(path, body)))

    # ------------------------------------------------------------- signing in and out
    def callback(self, r: "Request"):
        forget = self.cookie(self.login_cookie, "", 0)
        try:
            person, email = self.login.finish(r.query, r.cookies.get(self.login_cookie, ""))
        except LoginError as exc:
            print(f"sign-in failed: {exc}", file=sys.stderr)
            return self.go("/signin?problem=failed", [forget])
        if email not in self.invited:
            return self.go("/signin?problem=no_invite", [forget])
        person = "google:" + person
        key = secrets.token_urlsafe(32)  # new on every sign-in; only its hash is stored
        self.store.add_session(_digest(key), person, email, self.clock() + dt.timedelta(days=SESSION_DAYS))
        return self.go("/", [forget, self.cookie(self.session_cookie, key, SESSION_DAYS * 86400)])

    def sign_out(self, r: "Request"):
        key = r.cookies.get(self.session_cookie)
        if key:
            self.store.end_session(_digest(key))
        return self.go("/signin", [self.cookie(self.session_cookie, "", 0)])

    # ------------------------------------------------------------- first use, and leaving
    def start(self, r: "Request"):
        """Make the person's workspace. Only the made-up notes can be replaced, and only after a clear yes."""
        who = self.who(r)
        if not who:
            return self.go("/signin")
        form, lang = r.form(), self.lang(r)
        self.check_token(r, form.get("token", ""))
        found = self.store.load(who["person"])
        if found and not web_space.is_demo(found[1]):
            return self.go("/")
        today = self.clock().date()
        if form.get("demo") and not found:
            self.store.create(who["person"], web_space.new_demo(lang, today))
            return self.go("/")
        answers = web_pages.answers(form, lang)
        if answers is None:
            return self.start_page(r, found, form, "missing")
        if found and form.get("replace") != "yes":
            return self.start_page(r, found, form, "tick")
        files = web_space.new_own(answers, today)
        if not found:
            self.store.create(who["person"], files)
        elif not self.store.save(who["person"], found[0], files):
            raise ApiError(503, "busy", "saved from another device at the same time; try again")
        return self.go("/")

    def start_page(self, r: "Request", found, form: dict | None = None, problem: str = ""):
        body = web_pages.start(self.lang(r), self.token(r), bool(found), form, problem)
        return self.page(r, "start", body, 400 if problem else 200)

    def delete(self, r: "Request"):
        who = self.who(r)
        if not who:
            return self.go("/signin")
        form = r.form()
        self.check_token(r, form.get("token", ""))
        if form.get("sure") != "yes":
            return self.page(r, "delete", web_pages.delete(self.lang(r), self.token(r), "tick"), 400)
        self.store.delete(who["person"])
        return self.go("/signin?note=deleted", [self.cookie(self.session_cookie, "", 0)])

    # ------------------------------------------------------------- the site's own pages (web_pages.py)
    def lang(self, r: "Request") -> str:
        for choice in (r.query.get("lang", [""])[0], r.cookies.get("lang", "")):
            if choice in WORDS:
                return choice
        return "ar" if r.header("Accept-Language").lower().startswith("ar") else "en"

    def page(self, r: "Request", title: str, body: str, status: int = 200):
        lang = self.lang(r)
        headers = [("Content-Type", "text/html; charset=utf-8")]
        if r.query.get("lang"):
            headers.append(self.cookie("lang", lang, 31536000))
        return status, headers, web_pages.whole(lang, WORDS[lang][title], body)

    def sign_in_page(self, r: "Request"):
        if self.who(r):
            return self.go("/")
        note = (r.query.get("problem") or r.query.get("note") or [""])[0]
        return self.page(r, "title", web_pages.sign_in(self.lang(r), note))

    # ------------------------------------------------------------- answers
    def cookie(self, name: str, value: str, seconds: int) -> tuple[str, str]:
        return "Set-Cookie", (f"{name}={value}; Path=/; Max-Age={seconds}; HttpOnly; SameSite=Lax"
                              + ("; Secure" if self.secure else ""))

    @staticmethod
    def go(where: str, headers: list | None = None):
        return 303, [("Location", where), *(headers or [])], b""

    @staticmethod
    def json(status: int, data: object):
        return status, [("Content-Type", "application/json; charset=utf-8")], json.dumps(data, ensure_ascii=False).encode("utf-8")

    def error(self, err: ApiError):
        data = {"code": err.code, "message": err.message}
        if err.details:
            data["details"] = err.details
        return self.json(err.status, {"error": data})


class Request:
    def __init__(self, environ: dict):
        self.environ = environ
        self.method = environ.get("REQUEST_METHOD", "GET")
        self.path = environ.get("PATH_INFO") or "/"
        self.query = parse_qs(environ.get("QUERY_STRING", ""))
        self.host = environ.get("HTTP_HOST", "").lower()
        self.origin = environ.get("HTTP_ORIGIN", "")
        try:
            self.cookies = {k: m.value for k, m in SimpleCookie(environ.get("HTTP_COOKIE", "")).items()}
        except CookieError:
            self.cookies = {}

    def header(self, name: str) -> str:
        return self.environ.get("HTTP_" + name.upper().replace("-", "_"), "")

    def body(self) -> bytes:
        try:
            length = int(self.environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= ui_server.MAX_BODY:
            raise ApiError(413, "invalid", "request body too large")
        return self.environ["wsgi.input"].read(length)

    def form(self) -> dict:
        try:
            return {k: v[0] for k, v in parse_qs(self.body().decode("utf-8"), max_num_fields=20).items()}
        except ValueError:
            raise ApiError(400, "invalid", "the form could not be read") from None

    def json(self) -> dict:
        try:
            body = json.loads(self.body().decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "invalid", "body must be JSON") from None
        if not isinstance(body, dict):
            raise ApiError(400, "invalid", "body must be a JSON object")
        return body
