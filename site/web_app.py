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
import html
import json
import secrets
import sys
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs, urlsplit

import web_space
from web_login import LoginError
from web_store import now

ui_server = web_space.ui_server
ApiError = ui_server.ApiError
SESSION_DAYS = 30
LOGIN_SECONDS = 600
READS = ("/api/board", "/api/flow", "/api/fit", "/api/week")
CHANGES = ("/api/capture", "/api/capture/preview", "/api/triage/apply", "/api/done", "/api/radar/sweep")

WORDS = {
    "en": {
        "title": "Sign in", "lead": "Collect what arrives, decide on it, and see your week.",
        "google": "Continue with Google", "account": "Your account", "signed": "You are signed in as",
        "invited": "This is a trial for a few invited people.",
        "demo": "You start with made-up notes. Please do not add private things yet: whoever runs this site can "
                "technically read what is saved here.",
        "no_invite": "This account is not on the invitation list. Ask the person who invited you, or use another account.",
        "failed": "Sign-in did not finish. Please try again.", "out": "Sign out", "back": "Back to my week",
        "other": "العربية", "other_code": "ar"},
    "ar": {
        "title": "تسجيل الدخول", "lead": "اجمع ما يصلك، وقرّر بشأنه، وشاهد أسبوعك.",
        "google": "المتابعة بحساب Google", "account": "حسابك", "signed": "أنت مسجّل الدخول بحساب",
        "invited": "هذه نسخة تجريبية لعدد قليل من المدعوين.",
        "demo": "ستبدأ بملاحظات خيالية. من فضلك لا تضف أشياء خاصة الآن: من يدير هذا الموقع يستطيع تقنيًا قراءة ما يُحفظ هنا.",
        "no_invite": "هذا الحساب ليس في قائمة المدعوين. اسأل من دعاك، أو استخدم حسابًا آخر.",
        "failed": "لم يكتمل تسجيل الدخول. حاول مرة أخرى.", "out": "تسجيل الخروج", "back": "العودة إلى أسبوعي",
        "other": "English", "other_code": "en"},
}
MARK = ('<svg viewBox="8 6 48 54" class="mark" aria-hidden="true"><path d="M19 53V28a14.5 14.5 0 1 1 14.5 14.5H29" '
        'pathLength="1"/><circle cx="33.5" cy="28" r="5.2"/></svg>')
PAGE = """<!doctype html><html lang="{lang}" dir="{dir}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{title} · personal-os</title><meta name="theme-color" content="#f4f8f7">
<link rel="icon" href="/icon.svg" type="image/svg+xml"><link rel="stylesheet" href="/app.css">
</head><body><div id="app"><main class="alone">{body}</main></div></body></html>"""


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
        if r.path == "/account":
            return self.account_page(r, who)
        if r.path not in ("/", "/index.html"):
            raise ApiError(404, "not_found", "not found")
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
        if not hmac.compare_digest(r.header(ui_server.TOKEN_HEADER).encode("utf-8"), self.token(r).encode("ascii")):
            raise ApiError(401, "bad_token", "reload the page")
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
        if self.store.load(person) is None:
            self.store.create(person, web_space.new_demo(self.lang(r), self.clock().date()))
        key = secrets.token_urlsafe(32)  # new on every sign-in; only its hash is stored
        self.store.add_session(_digest(key), person, email, self.clock() + dt.timedelta(days=SESSION_DAYS))
        return self.go("/", [forget, self.cookie(self.session_cookie, key, SESSION_DAYS * 86400)])

    def sign_out(self, r: "Request"):
        key = r.cookies.get(self.session_cookie)
        if key:
            self.store.end_session(_digest(key))
        return self.go("/signin", [self.cookie(self.session_cookie, "", 0)])

    # ------------------------------------------------------------- the two small pages
    def lang(self, r: "Request") -> str:
        for choice in (r.query.get("lang", [""])[0], r.cookies.get("lang", "")):
            if choice in WORDS:
                return choice
        return "ar" if r.header("Accept-Language").lower().startswith("ar") else "en"

    def page(self, r: "Request", title: str, body: str):
        lang = self.lang(r)
        headers = [("Content-Type", "text/html; charset=utf-8")]
        if r.query.get("lang"):
            headers.append(self.cookie("lang", lang, 31536000))
        text = PAGE.format(lang=lang, dir="rtl" if lang == "ar" else "ltr", title=title, body=MARK + body)
        return 200, headers, text.encode("utf-8")

    def sign_in_page(self, r: "Request"):
        if self.who(r):
            return self.go("/")
        w = WORDS[self.lang(r)]
        problem = r.query.get("problem", [""])[0]
        note = f'<p class="problem" role="alert">{w[problem]}</p>' if problem in ("failed", "no_invite") else ""
        return self.page(r, w["title"], (
            f'<h1>personal-os</h1><p>{w["lead"]}</p>{note}<a class="main-action" href="/login/google">{w["google"]}</a>'
            f'<p class="fine">{w["invited"]} {w["demo"]}</p>'
            f'<a class="quiet" href="/signin?lang={w["other_code"]}" lang="{w["other_code"]}">{w["other"]}</a>'))

    def account_page(self, r: "Request", who: dict):
        w = WORDS[self.lang(r)]
        return self.page(r, w["account"], (
            f'<h1>{w["account"]}</h1><p>{w["signed"]} <bdi>{html.escape(who["email"])}</bdi></p>'
            f'<p class="fine">{w["demo"]}</p><a class="main-action" href="/">{w["back"]}</a>'
            f'<form method="post" action="/signout"><button class="second-action">{w["out"]}</button></form>'))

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

    def json(self) -> dict:
        try:
            length = int(self.environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= ui_server.MAX_BODY:
            raise ApiError(413, "invalid", "request body too large")
        try:
            body = json.loads(self.environ["wsgi.input"].read(length).decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "invalid", "body must be JSON") from None
        if not isinstance(body, dict):
            raise ApiError(400, "invalid", "body must be a JSON object")
        return body
