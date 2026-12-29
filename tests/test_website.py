"""The hosted site (website/): sign-in, separate workspaces, and the same rules as on a computer.

Runs on the in-memory store. Set POS_TEST_MONGODB_URI to run every test on a real MongoDB as well.
"""
import datetime as dt
import http.client
import io
import json
import os
import re
import sys
import threading
import uuid
import zipfile
from urllib.parse import urlencode, urlsplit

import pytest

from conftest import ROOT

sys.path.insert(0, str(ROOT / "website"))
import try_locally  # noqa: E402
import web_app  # noqa: E402
import web_login  # noqa: E402
import web_space  # noqa: E402
import web_store  # noqa: E402

MONGO = os.environ.get("POS_TEST_MONGODB_URI")


@pytest.fixture(params=["memory", "mongodb"] if MONGO else ["memory"])
def store(request):
    if request.param == "memory":
        yield web_store.MemoryStore()
        return
    from pymongo import MongoClient
    name = f"pos_test_{uuid.uuid4().hex[:10]}"
    yield web_store.MongoStore(MONGO, name)
    MongoClient(MONGO).drop_database(name)


@pytest.fixture
def site(store):
    origin, app, stop = try_locally.start(store=store)
    yield origin, app
    stop()


class Browser:
    """Keeps cookies per host, like a browser, and follows nothing by itself."""

    def __init__(self, origin):
        self.origin, self.cookies, self.token = origin, {}, ""

    def ask(self, method, url, body=None, headers=None):
        u = urlsplit(url if "://" in url else self.origin + url)
        con = http.client.HTTPConnection("127.0.0.1", u.port, timeout=20)
        ours = f"{u.scheme}://{u.netloc}" == self.origin
        head = {"Host": u.netloc, **({"Cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items())} if ours and self.cookies else {}),
                **(headers or {})}
        con.request(method, u.path + (f"?{u.query}" if u.query else ""), body, {k: v for k, v in head.items() if v is not None})
        r = con.getresponse()
        text = r.read().decode("utf-8", "replace")
        for value in r.headers.get_all("Set-Cookie") or []:
            name, _, rest = value.partition("=")
            self.cookies[name] = rest.split(";")[0]
            if "Max-Age=0" in value:
                self.cookies.pop(name)
        con.close()
        return r.status, r.headers, text

    def form(self, path, **fields):
        page = self.ask("GET", path)[2]
        token = re.search(r'name="token" value="(\w+)"', page).group(1)
        return self.ask("POST", path, urlencode({"token": token, **fields}), {"Origin": self.origin})

    def sign_in(self, who, lang="en", demo=True):
        _, h, _ = self.ask("GET", "/login/google")
        _, _, page = self.ask("GET", h["Location"])
        back = re.search(rf'id="{who}" href="([^"]+)"', page).group(1).replace("&amp;", "&")
        result = self.ask("GET", back, headers={"Accept-Language": lang})
        if result[1]["Location"] == "/" and demo:
            self.cookies["lang"] = lang
            if self.ask("GET", "/")[1]["Location"] == "/start":
                assert self.form("/start", demo="yes")[1]["Location"] == "/"
            self.token = re.search(r'token" content="(\w+)"', self.ask("GET", "/")[2]).group(1)
        return result

    def get(self, path, **headers):
        s, _, t = self.ask("GET", path, headers=headers)
        return s, json.loads(t)

    def post(self, path, body, **headers):
        s, _, t = self.ask("POST", path, json.dumps(body), {"Origin": self.origin, "X-Personal-OS-Token": self.token, **headers})
        return s, json.loads(t)


def signed_in(origin, who, **kw):
    b = Browser(origin)
    assert b.sign_in(who, **kw)[1]["Location"] == "/"
    return b


# ----------------------------------------------------------------- getting in
def test_nothing_is_readable_without_signing_in(site):
    b = Browser(site[0])
    assert b.ask("GET", "/")[1]["Location"] == "/signin"
    for path in ("/account", "/account/download", "/account/delete", "/start"):
        assert b.ask("GET", path)[1]["Location"] == "/signin"
    for path in ("/start", "/account/delete"):
        assert b.ask("POST", path, "demo=yes&sure=yes", {"Origin": b.origin})[1]["Location"] == "/signin"
    for path in web_app.READS + ("/api/let-go/parked", "/api/config", "/api/phone"):
        assert b.get(path)[0] == 401
    for path in web_app.CHANGES:
        assert b.post(path, {"text": "x"})[0] == 401


def test_only_invited_people_get_in_and_removal_works_at_once(site):
    origin, app = site
    b = Browser(origin)
    assert b.sign_in("omar")[1]["Location"] == "/signin?problem=no_invite"
    assert "pos_session" not in b.cookies and app.store.load("google:id-omar") is None
    alex = signed_in(origin, "alex")
    assert alex.get("/api/board")[0] == 200
    app.invited.discard("alex@example.com")
    assert alex.get("/api/board")[0] == 401


@pytest.mark.parametrize("bad", [
    {"nonce": "other"}, {"aud": "another-app"}, {"iss": "https://evil.example"}, {"exp": 1}, {"exp": None},
    {"email_verified": False}, {"email_verified": "true"}, {"email": ""}, {"sub": ""}])
def test_a_bad_answer_from_the_sign_in_provider_is_refused(bad):
    origin, _, stop = try_locally.start(change=lambda claims: {**claims, **bad})
    try:
        b = Browser(origin)
        assert b.sign_in("alex")[1]["Location"] == "/signin?problem=failed"
        assert "pos_session" not in b.cookies
    finally:
        stop()


def test_a_sign_in_link_only_works_in_the_browser_that_asked_for_it(site):
    victim, attacker = Browser(site[0]), Browser(site[0])
    _, h, _ = attacker.ask("GET", "/login/google")
    back = re.search(r'id="alex" href="([^"]+)"', attacker.ask("GET", h["Location"])[2]).group(1).replace("&amp;", "&")
    assert victim.ask("GET", back)[1]["Location"] == "/signin?problem=failed"
    victim.ask("GET", "/login/google")  # has a sign-in of its own going on
    assert victim.ask("GET", back)[1]["Location"] == "/signin?problem=failed"


def test_the_state_is_checked_before_anything_is_sent_to_the_provider():
    login = web_login.GoogleLogin("id", "secret", "https://pos.example/login/callback", exchange="http://127.0.0.1:9/never")
    kept = login.start()[1]
    for given in ({"state": ["other"], "code": ["c"]}, {"code": ["c"]}, {}):
        with pytest.raises(web_login.LoginError, match="state"):
            login.finish(given, kept)
    with pytest.raises(web_login.LoginError, match="state"):
        login.finish({"state": [""], "code": ["c"]}, "")


def test_the_page_lets_the_browser_name_its_origin(site):
    """With "no-referrer" browsers send "Origin: null" on forms, and signing out would be refused."""
    assert Browser(site[0]).ask("GET", "/signin")[1]["Referrer-Policy"] == "same-origin"


def test_signing_out_ends_the_session_even_for_a_copied_cookie(site):
    b = signed_in(site[0], "alex")
    copy = dict(b.cookies)
    assert b.ask("POST", "/signout", "", {"Origin": "https://evil.example"})[0] == 403
    assert b.ask("POST", "/signout", "", {"Origin": b.origin})[1]["Location"] == "/signin"
    b.cookies = copy
    assert b.get("/api/board")[0] == 401


def test_sessions_end_after_their_time_and_only_a_hash_is_stored(store):
    until = web_store.now() + dt.timedelta(minutes=1)
    store.add_session("k1", "p", "alex@example.com", until)
    store.add_session("k2", "p", "alex@example.com", web_store.now() - dt.timedelta(seconds=1))
    assert store.session("k1")["person"] == "p" and store.session("k2") is None
    assert re.fullmatch(r"[0-9a-f]{64}", web_app._digest("a key"))


# ----------------------------------------------------------------- one person, one workspace
def test_people_never_see_or_change_each_others_notes(site):
    alex, sara = signed_in(site[0], "alex"), signed_in(site[0], "sara")
    before = sara.get("/api/board")[1]
    s, item = alex.post("/api/capture", {"text": "Only Alex may read this"})
    assert s == 201
    assert "Only Alex" in json.dumps(alex.get("/api/board")[1])
    assert sara.get("/api/board")[1] == before
    # Sara knows the item's id and tries to reach it
    s, err = sara.post("/api/triage/apply", {"batch": [{"id": item["id"], "verdict": "drop", "reason": "x"}]})
    assert s == 404 and "Only Alex" not in json.dumps(err)
    # and tries to name Alex's workspace in every way a request can
    for extra in ("?person=google:id-alex", "?user=id-alex", "?root=../google:id-alex"):
        assert "Only Alex" not in json.dumps(sara.get("/api/board" + extra)[1])
    assert "Only Alex" not in json.dumps(sara.get("/api/board", **{"X-User": "google:id-alex", "X-Forwarded-User": "alex@example.com"})[1])
    s, _ = sara.post("/api/capture", {"text": "Sara's own", "person": "google:id-alex", "root": "/tmp"})
    assert s == 201 and "Sara's own" not in json.dumps(alex.get("/api/board")[1])
    # Alex's page token does not work with Sara's session
    assert sara.post("/api/capture", {"text": "x"}, **{"X-Personal-OS-Token": alex.token})[0] == 401


def test_two_devices_at_the_same_moment_lose_nothing(site):
    devices = [signed_in(site[0], "alex") for _ in range(4)]
    results = []

    def work(n, b):
        for i in range(3):
            for _ in range(40):  # "busy" means nothing was saved, so asking again is right
                s, _d = b.post("/api/capture", {"text": f"Note {n}-{i} from a device"})
                if s != 503:
                    break
            results.append(s)
    threads = [threading.Thread(target=work, args=x) for x in enumerate(devices)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results == [201] * 12
    texts = [i["text"] for i in devices[0].get("/api/board")[1]["undecided"]]
    assert len([t for t in texts if t.startswith("Note ")]) == len({t for t in texts if t.startswith("Note ")}) == 12


def test_a_failed_change_saves_nothing(site):
    origin, app = site
    b = signed_in(origin, "alex")
    before = app.store.load("google:id-alex")
    assert b.post("/api/triage/apply", {"batch": [{"id": "nope", "verdict": "drop", "reason": "x"}]})[0] == 404
    assert b.post("/api/capture/preview", {"text": "exam on friday"})[0] == 200
    assert app.store.load("google:id-alex") == before


# ----------------------------------------------------------------- first use
OWN = {"name": "Mona", "stage": "study", "track": "cybersecurity", "week": "saturday", "goal": "Pass the networks exam"}


def newcomer(origin, who="alex", **own):
    b = Browser(origin)
    assert b.sign_in(who, demo=False)[1]["Location"] == "/"
    if own:
        assert b.form("/start", **own)[1]["Location"] == "/"
        b.token = re.search(r'token" content="(\w+)"', b.ask("GET", "/")[2]).group(1)
    return b


def test_a_new_person_is_asked_first_and_gets_what_they_answered(site):
    origin, app = site
    b = newcomer(origin)
    assert app.store.load("google:id-alex") is None  # nothing is made before they choose
    for path in ("/", "/account", "/account/download", "/account/delete"):
        assert b.ask("GET", path)[1]["Location"] == "/start"
    assert b.get("/api/board")[0] == 401
    assert b.form("/start", **OWN)[1]["Location"] == "/"
    config = web_space._yaml.loads(app.store.load("google:id-alex")[1]["personal-os.yaml"])
    assert (config["name"], config["profile"], config["tracks"], config["week_start"], config["main_goal"]) == (
        "Mona", "student", ["cybersecurity"], "saturday", "Pass the networks exam") and "demo" not in config
    board = b.get("/api/board")[1]
    assert not board["undecided"] and {l["id"] for l in board["lanes"]} == {"courses", "study", "admin"}
    assert "Start my own" not in b.ask("GET", "/account")[2]


def test_a_field_outside_computing_works_too(site):
    b = newcomer(site[0], **{**OWN, "track": "general"})
    assert b.post("/api/capture", {"text": "Anatomy exam"})[0] == 201 
    questions = b.get("/api/fit")[1]["questions"]  # the profile's, then the field's
    assert questions[0].startswith("Does this help a course") and "Would someone you trust in your field recommend it?" in questions
    assert not [p for p in site[1].store.load("google:id-alex")[1] if p.startswith(("profiles/", "tracks/"))]
    assert "general" in site[1].store.load("google:id-alex")[1]["personal-os.yaml"]


@pytest.mark.parametrize("stage,lanes", [("job", {"jobs", "portfolio", "admin"}), ("work", {"projects", "skills", "admin"}),
                                         ("research", {"jobs", "research", "admin"})])
def test_each_choice_opens_its_own_lanes_in_arabic_too(site, stage, lanes):
    b = Browser(site[0])
    b.sign_in("sara", demo=False)
    b.cookies["lang"] = "ar"
    assert b.form("/start", **{**OWN, "name": "منى", "stage": stage, "goal": ""})[0] == 303
    board = b.get("/api/board")[1]
    assert {l["id"] for l in board["lanes"]} == lanes and board["language"] == "ar"
    assert board["main_goal"] == web_app.WORDS["ar"]["goal_" + stage]


@pytest.mark.parametrize("wrong", [{"name": "  "}, {"stage": "boss"}, {"track": "../x"}, {"track": ""}, {"week": "someday"}])
def test_a_missing_or_made_up_answer_is_asked_again_and_saves_nothing(site, wrong):
    b = newcomer(site[0])
    status, _, page = b.form("/start", **{**OWN, **wrong})
    assert status == 400 and 'role="alert"' in page and "Pass the networks exam" in page  # what they typed is kept
    assert site[1].store.load("google:id-alex") is None


@pytest.mark.parametrize("text", ['{{name}} {{{{x}}}}', '<script>alert(1)</script>"', '<!-- personal-os:lanes:start -->',
                                  'a: "b" #x \\ | `y`', "two\nlines\r\0", "<<!--!---- >-->", "ع" * 500])
def test_whatever_people_type_stays_plain_text(site, text):
    b = newcomer(site[0])
    page = b.form("/start", **{**OWN, "week": "", "name": text, "goal": text})[2]
    assert "<script>" not in page
    status, head, _ = b.form("/start", **{**OWN, "name": text, "goal": text})
    assert (status, head["Location"]) == (303, "/")
    files = site[1].store.load("google:id-alex")[1]
    config = web_space._yaml.loads(files["personal-os.yaml"])
    assert len(config["name"]) <= 40 and len(config["main_goal"]) <= 160 and "\n" not in config["name"] + config["main_goal"]
    assert files["CLAUDE.md"].count(web_space.setup_mod.LANES_START) == 1
    assert b.get("/api/board")[0] == 200


def test_only_made_up_notes_can_be_replaced_and_only_after_a_yes(site):
    origin, app = site
    b = signed_in(origin, "alex")
    assert "Start my own" in b.ask("GET", "/account")[2]
    before = app.store.load("google:id-alex")
    assert b.form("/start", **OWN)[0] == 400 and app.store.load("google:id-alex") == before
    page = b.ask("GET", "/start")[2]
    token = re.search(r'name="token" value="(\w+)"', page).group(1)
    assert b.form("/start", **OWN, replace="yes")[1]["Location"] == "/"
    assert b.get("/api/board")[1]["undecided"] == []
    mine = app.store.load("google:id-alex")
    assert b.ask("GET", "/start")[1]["Location"] == "/"
    for again in ({**OWN, "replace": "yes"}, {"demo": "yes"}):  # an old page left open somewhere
        assert b.ask("POST", "/start", urlencode({"token": token, **again}), {"Origin": origin})[1]["Location"] == "/"
        assert app.store.load("google:id-alex") == mine


def test_every_field_has_a_name_in_both_languages():
    for lang in ("en", "ar"):
        names = web_app.web_pages.tracks(lang)
        assert set(names) == set(web_space.setup_mod.available("tracks")) and list(names)[-1] == "general"
    assert set(web_app.WORDS["ar"]["tracks"]) == set(web_space.setup_mod.available("tracks"))


# ----------------------------------------------------------------- taking the notes away, and leaving
def test_the_download_is_the_persons_own_and_works_on_a_computer(site, tmp_path):
    alex, sara = newcomer(site[0], **OWN), newcomer(site[0], "sara", **{**OWN, "name": "Sara"})
    alex.post("/api/capture", {"text": "Only Alex may read this"})
    con = http.client.HTTPConnection("127.0.0.1", urlsplit(site[0]).port)
    got = {}
    for b in (alex, sara):
        con.request("GET", "/account/download", headers={"Host": urlsplit(b.origin).netloc,
                                                         "Cookie": "; ".join(f"{k}={v}" for k, v in b.cookies.items())})
        r = con.getresponse()
        assert r.headers["Content-Type"] == "application/zip" and "attachment" in r.headers["Content-Disposition"]
        assert r.headers["Cache-Control"] == "no-store"
        got[b] = zipfile.ZipFile(io.BytesIO(r.read()))
    con.close()
    inbox = "personal-os/inboxes/_capture/inbox.md"
    assert "Only Alex" in got[alex].read(inbox).decode() and "Only Alex" not in got[sara].read(inbox).decode()
    got[alex].extractall(tmp_path)
    folder = tmp_path / "personal-os"
    assert web_space.setup_mod.main(["--target", str(folder)]) == 0  # adds the tools, keeps the notes
    assert "Only Alex" in (folder / "inboxes/_capture/inbox.md").read_text(encoding="utf-8")
    assert (folder / "tools" / "triage.py").exists()


def test_deleting_the_account_removes_everything_on_every_device_and_nobody_else(site):
    origin, app = site
    phone, laptop, sara = newcomer(origin, **OWN), signed_in(origin, "alex"), newcomer(origin, "sara", **OWN)
    assert phone.form("/account/delete")[0] == 400 and app.store.load("google:id-alex")  # the box was not ticked
    old = dict(phone.cookies)
    status, head, _ = phone.form("/account/delete", sure="yes")
    assert (status, head["Location"]) == (303, "/signin?note=deleted") and "pos_session" not in phone.cookies
    assert app.store.load("google:id-alex") is None
    phone.cookies = old
    for b in (phone, laptop):
        assert b.get("/api/board")[0] == 401 and b.post("/api/capture", {"text": "late"})[0] == 401
    assert app.store.load("google:id-alex") is None
    assert sara.get("/api/board")[0] == 200
    assert "were deleted" in phone.ask("GET", "/signin?note=deleted")[2]
    assert newcomer(origin).ask("GET", "/")[1]["Location"] == "/start"  # coming back is a fresh start


@pytest.mark.parametrize("path,fields", [("/account/delete", {"sure": "yes"}), ("/start", {**OWN, "replace": "yes"})])
def test_nobody_else_can_send_these_forms(site, path, fields):
    alex, sara = signed_in(site[0], "alex"), signed_in(site[0], "sara")
    before = site[1].store.load("google:id-alex")
    theirs = re.search(r'name="token" value="(\w+)"', sara.ask("GET", path)[2]).group(1)
    own = re.search(r'name="token" value="(\w+)"', alex.ask("GET", path)[2]).group(1)
    for token, origin in ((theirs, alex.origin), ("", alex.origin), (own, "https://evil.example"), (own, "null")):
        assert alex.ask("POST", path, urlencode({**fields, "token": token}), {"Origin": origin})[0] in (401, 403)
    assert site[1].store.load("google:id-alex") == before


# ----------------------------------------------------------------- the same rules
def test_the_cap_holds_on_the_site_too(site):
    b = signed_in(site[0], "alex")
    board = b.get("/api/board")[1]
    lane = next(l["id"] for l in board["lanes"] if not l["person"])
    codes = []
    for n in range(board["cap"] + 1):
        _, item = b.post("/api/capture", {"text": f"Commitment number {n}"})
        codes.append(b.post("/api/triage/apply", {"batch": [{"id": item["id"], "verdict": "do", "lane": lane}]}))
    assert codes[-1][0] == 409 and codes[-1][1]["error"]["code"] == "cap_reached"
    assert b.get("/api/board")[1]["status"]["active_commitments"] == board["cap"]


def test_notes_live_in_the_store_and_match_what_setup_writes(site):
    origin, app = site
    b = signed_in(origin, "sara", lang="ar")
    assert b.get("/api/board")[1]["language"] == "ar"
    b.post("/api/capture", {"text": "امتحان الإحصاء"})
    files = app.store.load("google:id-sara")[1]
    assert "امتحان الإحصاء" in files["inboxes/_capture/inbox.md"] and "personal-os.yaml" in files
    assert not [p for p in files if p.startswith(("tools/", "ui/", ".personal-os/")) or p.endswith("settings.local.json")]
    again = signed_in(origin, "sara")  # signing in again keeps the notes
    assert "امتحان الإحصاء" in json.dumps(again.get("/api/board")[1], ensure_ascii=False)


def test_a_full_workspace_is_refused_and_unchanged(site, monkeypatch):
    b = signed_in(site[0], "alex")
    before = b.get("/api/board")[1]
    monkeypatch.setattr(web_space, "MAX_BYTES", 1000)
    s, err = b.post("/api/capture", {"text": "one more"})
    assert s == 413 and err["error"]["code"] == "full"
    assert b.get("/api/board")[1] == before


@pytest.mark.parametrize("path", ["../out.md", "/etc/x", "a/../../b", "c:\\x", "a\\b", ""])
def test_stored_paths_cannot_leave_the_folder(tmp_path, path):
    with pytest.raises(ValueError):
        web_space.write(tmp_path / "ws", {path: "x"})


def test_the_date_is_the_persons_own_but_never_impossible(site):
    origin, app = site
    app.clock = lambda: dt.datetime(2026, 12, 29, 23, 0, tzinfo=dt.timezone.utc)
    app.store.create("google:id-alex", web_space.new_demo("en", dt.date(2026, 12, 29)))
    b = Browser(origin)
    key = "k" * 43
    app.store.add_session(web_app._digest(key), "google:id-alex", "alex@example.com", web_store.now() + dt.timedelta(days=9))
    b.cookies["pos_session"] = key
    day = lambda d: b.get("/api/board", **{"X-Personal-OS-Day": d})[1]["today"]  # noqa: E731
    assert day("2026-12-30") == "2026-12-30" and day("2026-12-28") == "2026-12-28"
    assert day("2027-05-01") == day("nonsense") == day("") == "2026-12-29"


# ----------------------------------------------------------------- the web's usual tricks
def test_other_sites_cannot_make_changes(site):
    b = signed_in(site[0], "alex")
    for origin in ("https://evil.example", "null", None):
        assert b.post("/api/capture", {"text": "x"}, Origin=origin)[0] == 403
    assert b.post("/api/capture", {"text": "x"}, **{"X-Personal-OS-Token": "wrong"})[0] == 401
    assert b.ask("GET", "/api/board", headers={"Host": "evil.example"})[0] == 403
    assert b.ask("PUT", "/api/capture", "{}")[0] == 405


def test_only_the_page_files_are_served_and_computer_only_parts_are_closed(site):
    b = signed_in(site[0], "alex")
    assert b.ask("GET", "/app.js")[0] == 200
    for path in ("/../setup.py", "/%2e%2e/setup.py", "/website/wsgi.py", "/tools/triage.py", "/personal-os.yaml"):
        assert b.ask("GET", path)[0] == 404
    for path in ("/api/config", "/api/phone", "/api/connectors", "/api/status", "/api/let-go/../config"):
        assert b.ask("GET", path)[0] == 404
    for path in ("/api/pair", "/api/phone/code"):
        assert b.post(path, {})[0] == 404
    assert b.post("/api/capture", {"text": "y" * 70_000})[0] == 413


def test_cookies_and_headers_on_the_real_address(store):
    class Login:
        start = staticmethod(lambda: ("https://accounts.google.com/x", "a.b.c"))
        finish = staticmethod(lambda q, k: ("1", "alex@example.com"))
    app = web_app.Site(store, Login, "https://pos.example", [" Alex@Example.com "])
    seen = {}

    def ask(path):
        env = {"REQUEST_METHOD": "GET", "PATH_INFO": path, "HTTP_HOST": "pos.example", "wsgi.input": io.BytesIO()}
        app(env, lambda status, headers: seen.update(status=status, headers=headers))
        return [v for k, v in seen["headers"] if k == "Set-Cookie"]
    cookies = ask("/login/callback")
    session = next(c for c in cookies if c.startswith("__Host-pos_session="))
    assert all(x in session for x in ("; Secure", "; HttpOnly", "; SameSite=Lax", "; Path=/")) and "Domain" not in session
    ask("/signin")
    names = dict(seen["headers"])
    assert "default-src 'self'" in names["Content-Security-Policy"] and "Strict-Transport-Security" in names


def test_problem_text_is_never_taken_from_the_address(site):
    page = Browser(site[0]).ask("GET", "/signin?" + urlencode({"problem": "<script>x", "lang": "<b>"}))[2]
    assert "<script>x" not in page and "<b>" not in page
    ar = Browser(site[0]).ask("GET", "/signin?lang=ar")[2]
    assert 'dir="rtl"' in ar and web_app.WORDS["ar"]["private"] in ar
    assert set(web_app.WORDS["en"]) == set(web_app.WORDS["ar"])


def test_logs_hold_no_notes_or_addresses(site, capfd, monkeypatch):
    b = signed_in(site[0], "alex")

    def broken(*a, **k):
        raise RuntimeError("secret note text")
    monkeypatch.setattr(web_space, "run", broken)
    s, err = b.post("/api/capture", {"text": "secret note text"})
    out = "".join(capfd.readouterr())
    assert s == 500 and "RuntimeError" in out and "secret" not in out + json.dumps(err) and "example.com" not in out


def test_the_real_site_refuses_to_start_half_configured():
    source = (ROOT / "website" / "wsgi.py").read_text(encoding="utf-8")
    space = {"__name__": "__main__", "__file__": str(ROOT / "website" / "wsgi.py")}
    exec(compile(source, "wsgi.py", "exec"), space)
    with pytest.raises(RuntimeError, match="MONGODB_URI"):
        space["build"]({"SITE_ORIGIN": "https://pos.example"})
    full = dict.fromkeys(("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "MONGODB_URI", "INVITED_EMAILS"), "x")
    with pytest.raises(RuntimeError, match="https"):
        space["build"]({**full, "SITE_ORIGIN": "http://pos.example"})
    assert "try_locally" not in source  # the stand-in can never be part of the real site
