"""The website's own pages: sign in, first use, account and deleting the account. Plain HTML, no script."""
from __future__ import annotations

import html
import re

import web_space

# answer on the page -> the profile and focus setup.py knows
STAGES = {"study": {"profile": "student"}, "job": {"profile": "graduate", "focus": "job-search"},
          "work": {"profile": "working"},
          "research": {"profile": "graduate", "focus": "research"}}
WEEK_STARTS = ("saturday", "sunday", "monday")
MAX_NAME, MAX_GOAL = 40, 160

WORDS = {
    "en": {
        "title": "Sign in", "lead": "Collect what arrives, decide on it, and see your week.",
        "google": "Continue with Google", "account": "Your account", "signed": "You are signed in as",
        "invited": "This is a trial for a few invited people.",
        "private": "Please do not add private things: whoever runs this site can technically read what is saved here.",
        "no_invite": "This account is not on the invitation list. Ask the person who invited you, or use another account.",
        "failed": "Sign-in did not finish. Please try again.", "out": "Sign out", "back": "Back to my week",
        "deleted": "Your account and all your notes were deleted.",
        "other": "العربية", "other_code": "ar",
        "start": "Set up your week", "start_lead": "A few answers, and your lanes are ready.",
        "name": "What should we call you?", "stage": "What are you doing now?",
        "study": "Studying", "study_hint": "Courses, study and admin",
        "job": "Looking for a job", "job_hint": "Jobs, portfolio and admin",
        "work": "Working", "work_hint": "Projects, skills and admin",
        "research": "Doing research", "research_hint": "Research, jobs and admin",
        "track": "What is your field?", "week": "Which day does your week start?",
        "saturday": "Saturday", "sunday": "Sunday", "monday": "Monday",
        "goal": "What is your main goal right now?", "goal_hint": "One sentence. You can leave it empty.",
        "goal_study": "Finish this term with every deadline met.", "goal_job": "Find a full-time job in my field.",
        "goal_work": "Finish what matters at work each week and keep learning.",
        "goal_research": "Move my research forward every week.",
        "create": "Create my workspace", "demo": "Look around with made-up notes first",
        "missing": "Please answer every question except the goal.",
        "demo_now": "You are looking at made-up notes.", "own": "Start my own workspace",
        "replace": "This deletes the made-up notes, and anything you added to them.",
        "replace_ok": "Yes, delete the made-up notes",
        "data": "Your notes", "download": "Download my notes",
        "download_hint": "A ZIP file with every note as plain text.",
        "delete": "Delete my account", "delete_lead": "This deletes your notes and signs you out on every device. "
                                                      "It cannot be undone, so download your notes first if you want a copy.",
        "delete_rest": "Your address stays on the invitation list, so you can start again. "
                       "Ask the person who invited you to take it off.",
        "delete_ok": "Yes, delete all my notes", "keep": "Keep my account",
        "tick": "Tick the box first, to be sure.",
        "tracks": {}},
    "ar": {
        "title": "تسجيل الدخول", "lead": "اجمع ما يصلك، وقرّر بشأنه، وشاهد أسبوعك.",
        "google": "المتابعة بحساب Google", "account": "حسابك", "signed": "أنت مسجّل الدخول بحساب",
        "invited": "هذه نسخة تجريبية لعدد قليل من المدعوين.",
        "private": "من فضلك لا تضف أشياء خاصة: من يدير هذا الموقع يستطيع تقنيًا قراءة ما يُحفظ هنا.",
        "no_invite": "هذا الحساب ليس في قائمة المدعوين. اسأل من دعاك، أو استخدم حسابًا آخر.",
        "failed": "لم يكتمل تسجيل الدخول. حاول مرة أخرى.", "out": "تسجيل الخروج", "back": "العودة إلى أسبوعي",
        "deleted": "تم حذف حسابك وكل ملاحظاتك.",
        "other": "English", "other_code": "en",
        "start": "جهّز أسبوعك", "start_lead": "بضع إجابات، وتصبح مساراتك جاهزة.",
        "name": "بماذا نناديك؟", "stage": "ماذا تفعل الآن؟",
        "study": "أدرس", "study_hint": "المقررات والمذاكرة والأمور الإدارية",
        "job": "أبحث عن عمل", "job_hint": "الوظائف ومعرض الأعمال والأمور الإدارية",
        "work": "أعمل في وظيفة", "work_hint": "المشاريع والمهارات والأمور الإدارية",
        "research": "أعمل على بحث", "research_hint": "البحث والوظائف والأمور الإدارية",
        "track": "ما مجالك؟", "week": "بأي يوم يبدأ أسبوعك؟",
        "saturday": "السبت", "sunday": "الأحد", "monday": "الاثنين",
        "goal": "ما هدفك الرئيسي الآن؟", "goal_hint": "جملة واحدة. يمكنك تركها فارغة.",
        "goal_study": "إنهاء هذا الفصل مع الالتزام بكل المواعيد.", "goal_job": "الحصول على وظيفة بدوام كامل في مجالي.",
        "goal_work": "إنهاء المهم في عملي كل أسبوع والاستمرار في التعلّم.",
        "goal_research": "التقدّم في بحثي كل أسبوع.",
        "create": "أنشئ مساحتي", "demo": "ألقِ نظرة أولًا بملاحظات خيالية",
        "missing": "من فضلك أجب عن كل الأسئلة ما عدا الهدف.",
        "demo_now": "أنت تشاهد ملاحظات خيالية.", "own": "ابدأ مساحتي الخاصة",
        "replace": "هذا يحذف الملاحظات الخيالية وأي شيء أضفته إليها.",
        "replace_ok": "نعم، احذف الملاحظات الخيالية",
        "data": "ملاحظاتك", "download": "تنزيل ملاحظاتي",
        "download_hint": "ملف ZIP فيه كل ملاحظاتك كنص عادي.",
        "delete": "حذف حسابي", "delete_lead": "هذا يحذف ملاحظاتك ويسجّل خروجك من كل الأجهزة. لا يمكن التراجع عنه، "
                                              "فنزّل ملاحظاتك أولًا إن أردت نسخة منها.",
        "delete_rest": "يبقى بريدك في قائمة المدعوين لتستطيع البدء من جديد. اطلب ممن دعاك إزالته إن أردت.",
        "delete_ok": "نعم، احذف كل ملاحظاتي", "keep": "الاحتفاظ بحسابي",
        "tick": "ضع علامة في المربع أولًا للتأكيد.",
        "tracks": {"ai-ml": "الذكاء الاصطناعي وتعلّم الآلة", "cybersecurity": "الأمن السيبراني",
                   "data-engineering": "هندسة البيانات", "data-science": "علم البيانات",
                   "software-engineering": "هندسة البرمجيات", "web-development": "تطوير الويب", "general": "مجال آخر"}},
}
MARK = ('<svg viewBox="8 6 48 54" class="mark" aria-hidden="true"><path d="M19 53V28a14.5 14.5 0 1 1 14.5 14.5H29" '
        'pathLength="1"/><circle cx="33.5" cy="28" r="5.2"/></svg>')
PAGE = """<!doctype html><html lang="{lang}" dir="{dir}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{title} · personal-os</title><meta name="theme-color" content="#f4f8f7">
<link rel="icon" href="/icon.svg" type="image/svg+xml"><link rel="stylesheet" href="/app.css"><link rel="stylesheet" href="/site.css">
</head><body><div id="app"><main class="alone">{body}</main></div></body></html>"""


def whole(lang: str, title: str, body: str) -> bytes:
    return PAGE.format(lang=lang, dir="rtl" if lang == "ar" else "ltr", title=title, body=MARK + body).encode("utf-8")


def tracks(lang: str) -> dict:
    setup = web_space.setup_mod
    ids = sorted(setup.available("tracks"), key=lambda t: t == "general")  # "another field" comes last
    return {t: WORDS[lang]["tracks"].get(t) or setup.load_data("tracks", t)["name"] for t in ids}


def clean(text: str, limit: int) -> str:
    """One plain line. Template tags and hidden comments would otherwise mean something in the workspace's files."""
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    line = re.sub(r"\{{2,}", "{", re.sub(r"\}{2,}", "}", line))
    return re.sub(r"-{2,}>", "- >", re.sub(r"<!-+", "< ", line))[:limit].strip()


def answers(form: dict, lang: str) -> dict | None:
    """What setup.py needs, or None when an answer is missing or not one of the choices."""
    name, stage = clean(form.get("name", ""), MAX_NAME), form.get("stage")
    if not name or stage not in STAGES or form.get("track") not in tracks(lang) or form.get("week") not in WEEK_STARTS:
        return None
    return {"name": name, **STAGES[stage], "tracks": [form["track"]], "week_start": form["week"], "mode": "lite",
            "main_goal": clean(form.get("goal", ""), MAX_GOAL) or WORDS[lang]["goal_" + stage], "note_language": lang}


def _alert(text: str) -> str:
    return f'<p class="problem" role="alert">{text}</p>'


def _token(token: str) -> str:
    return f'<input type="hidden" name="token" value="{token}">'


def _choices(name: str, options, chosen: str) -> str:
    return "".join(
        f'<label class="choice"><input type="radio" name="{name}" value="{value}" required{" checked" if value == chosen else ""}>'
        f'<span>{html.escape(label)}{f"<small>{hint}</small>" if hint else ""}</span></label>' for value, label, hint in options)


def _tick(name: str, label: str) -> str:
    return f'<label class="confirm"><input type="checkbox" name="{name}" value="yes" required><span>{label}</span></label>'


def _other(w: dict, path: str) -> str:
    return f'<a class="quiet" href="{path}?lang={w["other_code"]}" lang="{w["other_code"]}">{w["other"]}</a>'


def sign_in(lang: str, note: str) -> str:
    w = WORDS[lang]
    said = _alert(w[note]) if note in ("failed", "no_invite") else f'<p role="status">{w[note]}</p>' if note == "deleted" else ""
    return (f'<h1>personal-os</h1><p>{w["lead"]}</p>{said}<a class="main-action" href="/login/google">{w["google"]}</a>'
            f'<p class="fine">{w["invited"]} {w["private"]}</p>{_other(w, "/signin")}')


def start(lang: str, token: str, in_demo: bool, form: dict | None = None, problem: str = "") -> str:
    w, form = WORDS[lang], form or {}
    value = lambda key: html.escape(form.get(key, ""), quote=True)  # noqa: E731
    warn = f'<p>{w["replace"]}</p>{_tick("replace", w["replace_ok"])}' if in_demo else ""
    look = "" if in_demo else (f'<form method="post" action="/start">{_token(token)}'
                               f'<button class="second-action" name="demo" value="yes">{w["demo"]}</button></form>')
    back = f'<a class="quiet" href="/account">{w["account"]}</a>' if in_demo else ""
    return (
        f'<h1>{w["start"]}</h1><p>{w["start_lead"]}</p>{_alert(w[problem]) if problem else ""}{look}'
        f'<form class="ask" method="post" action="/start">{_token(token)}'
        f'<label class="line"><span>{w["name"]}</span><input name="name" value="{value("name")}" maxlength="{MAX_NAME}" '
        f'autocomplete="given-name" dir="auto" required></label>'
        f'<fieldset><legend>{w["stage"]}</legend>'
        f'{_choices("stage", [(s, w[s], w[s + "_hint"]) for s in STAGES], form.get("stage", ""))}</fieldset>'
        f'<fieldset class="short"><legend>{w["track"]}</legend>'
        f'{_choices("track", [(t, n, "") for t, n in tracks(lang).items()], form.get("track", ""))}</fieldset>'
        f'<fieldset class="short"><legend>{w["week"]}</legend>'
        f'{_choices("week", [(d, w[d], "") for d in WEEK_STARTS], form.get("week", ""))}</fieldset>'
        f'<label class="line"><span>{w["goal"]}<small>{w["goal_hint"]}</small></span>'
        f'<input name="goal" value="{value("goal")}" maxlength="{MAX_GOAL}" autocomplete="off" dir="auto"></label>'
        f'{warn}<p class="fine">{w["private"]}</p><button class="main-action">{w["create"]}</button></form>'
        f'{back}{_other(w, "/start")}')


def account(lang: str, email: str, in_demo: bool) -> str:
    w = WORDS[lang]
    own = f'<section><p>{w["demo_now"]}</p><a class="second-action" href="/start">{w["own"]}</a></section>' if in_demo else ""
    return (f'<h1>{w["account"]}</h1><p>{w["signed"]} <bdi>{html.escape(email)}</bdi></p>'
            f'<a class="main-action" href="/">{w["back"]}</a>{own}'
            f'<section><h2>{w["data"]}</h2><p class="fine">{w["download_hint"]}</p>'
            f'<a class="second-action" href="/account/download">{w["download"]}</a></section>'
            f'<form method="post" action="/signout"><button class="second-action">{w["out"]}</button></form>'
            f'<p class="fine">{w["private"]}</p>'
            f'<a class="quiet danger" href="/account/delete">{w["delete"]}</a>{_other(w, "/account")}')


def delete(lang: str, token: str, problem: str = "") -> str:
    w = WORDS[lang]
    return (f'<h1>{w["delete"]}</h1><p>{w["delete_lead"]}</p><p class="fine">{w["delete_rest"]}</p>'
            f'{_alert(w[problem]) if problem else ""}'
            f'<a class="second-action" href="/account/download">{w["download"]}</a>'
            f'<form method="post" action="/account/delete">{_token(token)}{_tick("sure", w["delete_ok"])}'
            f'<button class="main-action warn">{w["delete"]}</button></form><a class="quiet" href="/account">{w["keep"]}</a>')
