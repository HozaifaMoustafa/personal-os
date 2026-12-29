// The personal-os page. Plain JavaScript, no build step, nothing to install.
// Captured text is data: it only ever reaches the page through textContent, never as HTML.
import { arabicQuestions, strings } from "./strings.js";

const DAY = 86400000;
const WEEKDAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
const app = document.getElementById("app");
const panel = document.getElementById("panel");
const toastBox = document.getElementById("toast");
const token = document.querySelector('meta[name="personal-os-token"]')?.content || "";
const hosted = Boolean(document.querySelector('meta[name="personal-os-site"]')); // signed in to the website, see website/
const onComputer = !hosted && ["127.0.0.1", "localhost"].includes(location.hostname);

let board = null;
let lang = navigator.language?.startsWith("ar") ? "ar" : "en";
let weekShift = 0;
let weeksShown = 1;
let extra = {}; // data only one screen needs: let-go lists, review numbers, phone state

// ---------------------------------------------------------------- small helpers
const t = (key, values = {}) => {
  const forms = (strings[lang][key] ?? strings.en[key]).split("|");
  return (values.n === 1 ? forms[0] : forms[forms.length - 1]).replace(/\{(\w+)\}/g, (_, name) => values[name]);
};

function h(tag, props = {}, ...children) {
  const el = tag === "svg" || tag === "path" || tag === "circle"
    ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (name.startsWith("on")) el.addEventListener(name.slice(2), value);
    else if (name === "vars") for (const [k, v] of Object.entries(value)) el.style.setProperty(k, v);
    else el.setAttribute(name, value === true ? "" : value);
  }
  el.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

const parse = (iso) => new Date(`${iso}T00:00:00Z`);
const iso = (date) => date.toISOString().slice(0, 10);
const addDays = (date, n) => new Date(date.getTime() + n * DAY);
const daysBetween = (a, b) => Math.round((parse(b) - parse(a)) / DAY);
const format = (value, options) =>
  new Intl.DateTimeFormat(lang === "ar" ? "ar-u-nu-latn" : "en-GB", { timeZone: "UTC", ...options })
    .format(typeof value === "string" ? parse(value) : value);
const shortDate = (d) => format(d, { weekday: "short", day: "numeric", month: "short" });
const longDate = (d) => format(d, { weekday: "long", day: "numeric", month: "long" });

async function api(path, body) {
  let response;
  try {
    const day = hosted ? { "X-Personal-OS-Day": new Date().toLocaleDateString("en-CA") } : {}; // the server is in another time zone
    response = await fetch(path, body === undefined ? { headers: day } : {
      method: "POST", body: JSON.stringify(body),
      headers: { "Content-Type": "application/json", "X-Personal-OS-Token": token, ...day },
    });
  } catch {
    throw Object.assign(new Error("offline"), { code: "offline" });
  }
  const data = await response.json().catch(() => ({}));
  if (response.ok) return data;
  const error = data.error || { code: "offline", message: response.statusText };
  if (error.code === "signed_out") location.assign("/signin");
  if (error.code === "bad_token" && !sessionStorage.getItem("reloaded")) {
    sessionStorage.setItem("reloaded", "1"); // the server restarted: its page carries the new token
    location.reload();
  }
  throw Object.assign(new Error(error.message), error);
}

const errorText = (e) => ({ offline: t(hosted ? "errNoInternet" : "errOffline"), full: t("errFull"), busy: t("errBusy"), not_found: t("errGone"), bad_code: t("errBadCode") })[e.code]
  || t("errOther", { text: e.message });

let toastTimer;
function toast(text, action) {
  clearTimeout(toastTimer);
  const button = action && h("button", { onclick: () => { toastBox.replaceChildren(); action.run(); } }, action.label);
  const message = h("p", {}, h("span", {}, text), button);
  // A modal dialog hides everything outside it, so the message has to live inside while it is open.
  (panel.open ? panel : document.body).append(toastBox);
  toastBox.replaceChildren(message);
  toastTimer = setTimeout(() => toastBox.replaceChildren(), action ? 8000 : 4500);
}

// ---------------------------------------------------------------- data
const laneOf = (id) => board.lanes.find((l) => l.id === id);
const laneHue = (id) => `var(--lane-${(board.lanes.findIndex((l) => l.id === id) % 8) + 1})`;
const lineItems = () => board.lanes.flatMap((l) => l.items.map((i) => ({ ...i, lane: l.id })));
const byDue = (a, b) => (a.due || "9999").localeCompare(b.due || "9999") || a.date.localeCompare(b.date);
const undecidedNow = () => board.undecided.filter((i) => !i.due || i.due >= board.today);

async function refresh(quiet = false) { // quiet: the page is already on screen, draw it again only if something changed
  const before = quiet && JSON.stringify([board, extra]);
  try {
    board = await api("/api/board");
    sessionStorage.removeItem("reloaded");
    lang = strings[board.language] ? board.language : "en";
    const page = route();
    if (page === "letgo") {
      const [parked, dropped, missed] = await Promise.all(["parked", "dropped", "missed"].map((k) => api(`/api/let-go/${k}`)));
      extra = { parked, dropped, missed };
    } else if (page === "review") {
      const [flow, week] = await Promise.all([api("/api/flow?weeks=6"), api("/api/week")]);
      extra = { flow, week };
    } else if (page === "phone" && onComputer) {
      extra = { phone: { ...(await api("/api/phone")), code: extra.phone?.code } };
    }
    if (page !== route() || before === JSON.stringify([board, extra])) return;
    render();
  } catch (e) {
    if (e.code === "not_paired") return renderPairing();
    if (board) toast(errorText(e));
    else renderProblem(e);
  }
}

// ---------------------------------------------------------------- frame
const ROUTES = ["today", "week", "capture", "lanes", "letgo", "review", "more", "phone"];
const small = matchMedia("(max-width: 860px)");
function route() {
  const name = location.hash.slice(1);
  if (ROUTES.includes(name) && (small.matches || !["today", "capture", "more"].includes(name))) return name;
  return small.matches ? "today" : "week";
}

function logo() {
  return h("svg", { viewBox: "8 6 48 54", class: "mark", "aria-hidden": "true" },
    h("path", { d: "M19 53V28a14.5 14.5 0 1 1 14.5 14.5H29", pathLength: "1" }),
    h("circle", { cx: "33.5", cy: "28", r: "5.2" }));
}

const accountLink = (cls) => (hosted ? h("a", { href: "/account", class: cls }, t("account")) : null);

// The maker's signature: a plain link. Nothing is loaded from there.
const signature = () => h("a", { href: "https://hozaifamoustafa.vercel.app", target: "_blank", rel: "noopener noreferrer", class: "maker" }, t("madeBy"));

function navLink(name, label, count) {
  return h("a", { href: `#${name}`, "aria-current": route() === name ? "page" : null }, label, count ? h("b", {}, count) : null);
}

function render() {
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
  const page = route();
  const screens = { today: todayScreen, week: weekScreen, capture: captureScreen, lanes: lanesScreen,
    letgo: letgoScreen, review: reviewScreen, more: moreScreen, phone: phoneScreen };
  const waiting = undecidedNow().length;
  const typed = captureText; // a refresh must not eat what is being typed
  const hadFocus = document.activeElement?.id === "capture-text";
  const decideButton = (count) => h("button", { onclick: openDecide }, t("decide"), count ? h("b", {}, count) : null);
  const side = h("aside", { class: "side" },
    h("a", { href: "#week", class: "brand" }, logo(), "personal-os"),
    h("nav", { "aria-label": t("menu") }, navLink("week", t("week")), decideButton(waiting), navLink("lanes", t("lanes")),
      navLink("letgo", t("letgo")), navLink("review", t("review"))),
    board.main_goal ? h("div", { class: "goal" }, h("strong", {}, t("mainGoal")), h("p", { dir: "auto" }, board.main_goal)) : null,
    onComputer ? h("a", { href: "#phone", class: "quiet", "aria-current": page === "phone" ? "page" : null }, t("phone")) : null, accountLink("quiet"), signature());
  const tabs = h("nav", { class: "tabs", "aria-label": t("menu") }, navLink("today", t("today")), decideButton(0),
    navLink("week", t("weekShort")), navLink("more", t("more")));
  const main = h("main", { class: `page-${page}` }, small.matches ? null : captureBox(), screens[page]());
  app.replaceChildren(side, main, tabs);
  if (typed) {
    const field = document.getElementById("capture-text");
    if (field) { field.value = typed; showPreview(); if (hadFocus) field.focus(); }
  }
}

function renderProblem(e) {
  app.replaceChildren(h("main", { class: "alone" }, logo(), h("h1", {}, "personal-os"), h("p", {}, errorText(e)),
    h("button", { class: "main-action", onclick: refresh }, t("retry"))));
}

function renderPairing() {
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
  const code = h("input", { id: "code", autocomplete: "one-time-code", autocapitalize: "characters", spellcheck: "false", maxlength: "12", required: true, dir: "ltr" });
  const problem = h("p", { class: "problem", role: "alert" });
  const submit = async (event) => {
    event.preventDefault();
    try {
      await api("/api/pair", { code: code.value });
      location.reload();
    } catch (e) { problem.textContent = errorText(e); code.select(); }
  };
  app.replaceChildren(h("main", { class: "alone" }, logo(), h("h1", {}, t("pairTitle")), h("p", {}, t("pairBody")),
    h("form", { onsubmit: submit }, h("label", { for: "code" }, t("pairCode")), code,
      h("button", { class: "main-action" }, t("pair")), problem)));
}

// ---------------------------------------------------------------- capture
let captureText = "";
let captureDeadline = null; // set only when the user picks a date over the one that was read
let previewTimer;
let previewRun = 0;

function captureBox(big = false) {
  const field = h(big ? "textarea" : "input", { rows: big ? 3 : null, id: "capture-text", placeholder: t("capturePlaceholder"), "aria-label": t("capturePlaceholder"),
    autocomplete: "off", dir: "auto", maxlength: "2000",
    onkeydown: (e) => { if (big && e.key === "Enter" && !e.isComposing) { e.preventDefault(); field.form.requestSubmit(); } },
    oninput: () => {
      captureText = field.value;
      captureDeadline = null;
      clearTimeout(previewTimer);
      previewTimer = setTimeout(showPreview, 180);
    } });
  const submit = async (event) => {
    event.preventDefault();
    if (!captureText.trim()) return field.focus();
    const button = event.currentTarget.querySelector("button");
    button.disabled = true;
    try {
      await api("/api/capture", { text: captureText, deadline: captureDeadline });
      captureText = "";
      captureDeadline = null;
      toast(t("captured"));
      await refresh();
      document.getElementById("capture-text")?.focus();
    } catch (e) { toast(errorText(e)); button.disabled = false; }
  };
  return h("form", { class: "capture", onsubmit: submit }, field, h("button", {}, t("capture")),
    h("div", { id: "preview", "aria-live": "polite" }));
}

async function showPreview() {
  const run = ++previewRun;
  const box = document.getElementById("preview");
  if (!box) return;
  if (!captureText.trim()) return box.replaceChildren();
  let p;
  try { p = await api("/api/capture/preview", { text: captureText, deadline: captureDeadline }); } catch { return; }
  if (run !== previewRun || !box.isConnected) return; // a newer keystroke won
  const pick = h("input", { type: "date", "aria-label": t("setDate"), value: p.due,
    onchange: () => { captureDeadline = pick.value || null; showPreview(); } });
  box.replaceChildren(...[h("p", {}, h("strong", { dir: "auto" }, p.clean), " ", h("span", {}, p.due ? longDate(p.due) : t("noDate"))),
    p.alternative_due ? h("button", { type: "button", class: "chip", onclick: () => { captureDeadline = p.alternative_due; showPreview(); } },
      t("orDate", { date: shortDate(p.alternative_due) })) : null,
    pick, p.needs_date_hint ? h("small", {}, t("dateHint")) : null].filter(Boolean));
}

const captureScreen = () => h("section", {}, h("h1", {}, t("capturePlaceholder")), captureBox(true));

// ---------------------------------------------------------------- week
function weekStart() {
  const today = parse(board.today);
  const back = (today.getUTCDay() - WEEKDAYS.indexOf(board.week_start) + 7) % 7;
  return addDays(today, -back + weekShift * 7);
}

function dayNotes(date) {
  const day = iso(date);
  return [
    ...board.undecided.filter((i) => i.due === day && day >= board.today).map((i) =>
      h("button", { class: "note open", onclick: () => decideOne(i), title: `${i.text}, ${t("notDecided")}` },
        h("span", { dir: "auto" }, i.text), h("span", { class: "sr" }, `, ${t("notDecided")}`))),
    ...board.revisit.filter((i) => (i.revisit > board.today ? i.revisit : board.today) === day).map((i) =>
      h("button", { class: "note later", onclick: () => decideOne(i) }, h("span", { dir: "auto" }, t("lookAgain", { text: i.text })))),
    board.review_day && WEEKDAYS[date.getUTCDay()] === board.review_day ? h("a", { class: "note review", href: "#review" }, t("weeklyReview")) : null,
  ].filter(Boolean);
}

function weekStrip(start) {
  const days = [...Array(7).keys()].map((n) => addDays(start, n));
  const [first, last] = [iso(days[0]), iso(days[6])];
  const bars = lineItems().filter((i) => i.due && !i.done && i.due >= first && (i.date < i.due ? i.date : i.due) <= last).sort(byDue);
  const heads = days.map((d) => h("h3", { class: iso(d) === board.today ? "is-today" : null, "aria-current": iso(d) === board.today ? "date" : null },
    h("span", {}, format(d, { weekday: "short" })), " ", h("b", {}, format(d, { day: "numeric" }))));
  const rows = bars.map((i, row) => {
    const from = Math.max(0, daysBetween(first, i.date < i.due ? i.date : i.due));
    const to = Math.min(6, daysBetween(first, i.due));
    const span = daysBetween(i.date, i.due) + 1;
    const shownFrom = iso(days[from]);
    // The part of the bar up to today is darker, so time used is visible without a number.
    const used = Math.min(1, Math.max(0, (daysBetween(shownFrom, board.today) + 1) / (to - from + 1)));
    const ends = i.due > last ? "goes-on" : "";
    return h("div", { class: `bar ${ends} ${i.date < first ? "came-from" : ""}`, title: `${i.text}, ${t("due", { date: shortDate(i.due) })}`,
      vars: { "--from": from + 1, "--to": to + 2, "--row": row + 1, "--hue": laneHue(i.lane), "--used": `${used * 100}%`, "--n": row, "--days": span } },
      h("span", { dir: "auto" }, i.text), h("small", {}, i.due === board.today ? t("dueToday") : t("due", { date: shortDate(i.due) })));
  });
  const todayAt = days.findIndex((d) => iso(d) === board.today);
  return h("div", { class: "strip" },
    todayAt >= 0 ? h("div", { class: "glow", vars: { "--from": todayAt + 1 } }) : null,
    h("div", { class: "heads" }, heads), rows.length ? h("div", { class: "bars" }, rows) : null,
    h("div", { class: "notes" }, days.map((d) => h("div", {}, dayNotes(d)))));
}

function weekAgenda(start, count) {
  return h("div", { class: "agenda" }, [...Array(count).keys()].map((n) => {
    const d = addDays(start, n);
    const due = lineItems().filter((i) => i.due === iso(d) && !i.done);
    const notes = dayNotes(d);
    return h("section", { class: iso(d) === board.today ? "is-today" : null },
      h("h3", {}, h("span", {}, format(d, { weekday: "short" })), h("b", {}, format(d, { day: "numeric" }))),
      h("div", {}, due.map((i) => h("p", { class: "note mine", dir: "auto", vars: { "--hue": laneHue(i.lane) } }, i.text)), notes));
  }));
}

function weekScreen() {
  const start = weekStart();
  const end = addDays(start, weeksShown * 7 - 1);
  const long = { day: "numeric", month: "long" };
  const move = (n) => () => { weekShift = n === 0 ? 0 : weekShift + n; render(); };
  const size = (n, label) => h("button", { "aria-pressed": String(weeksShown === n), onclick: () => { weeksShown = n; render(); } }, label);
  const head = h("header", { class: "week-head" }, h("h1", {}, t("range", { from: format(start, long), to: format(end, long) })),
    h("div", { class: "tools" }, h("button", { onclick: move(-1) }, t("previous")), h("button", { onclick: move(0) }, t("today")),
      h("button", { onclick: move(1) }, t("next")), h("span", { class: "gap" }), size(1, t("oneWeek")), size(2, t("twoWeeks"))));
  if (small.matches) return h("section", {}, head, weekAgenda(start, weeksShown * 7));
  return h("section", {}, head, [...Array(weeksShown).keys()].map((n) => weekStrip(addDays(start, n * 7))),
    h("div", { class: "two" }, todoList(), decideList()));
}

// ---------------------------------------------------------------- to do
function timing(i) {
  if (!i.due) return i.age_days ? t("openDays", { n: i.age_days }) : t("openToday");
  if (i.due < board.today) return t("wasDue", { date: shortDate(i.due) });
  if (i.due === board.today) return t("dueToday");
  const total = daysBetween(i.date, i.due) + 1;
  return total > 1 ? t("dayOf", { n: daysBetween(i.date, board.today) + 1, total, date: shortDate(i.due) }) : t("due", { date: shortDate(i.due) });
}

function todoRow(i, withLane = true) {
  const box = h("button", { class: "tick", role: "checkbox", "aria-checked": String(!!i.done), "aria-label": t(i.done ? "markOpen" : "markDone", { text: i.text }) },
    h("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" }, h("path", { d: "M5 12.5l4.5 4.5L19 7.5", pathLength: "1" })));
  const row = h("li", { class: i.done ? "is-done" : null, vars: { "--hue": laneHue(i.lane) } }, box,
    h("div", {}, h("span", { dir: "auto" }, i.text), h("small", {}, i.done ? "" : timing(i))),
    withLane ? h("em", {}, laneOf(i.lane).title) : null);
  box.addEventListener("click", async () => {
    box.disabled = true;
    const undo = !!i.done;
    row.classList.toggle("is-done", !undo);
    box.setAttribute("aria-checked", String(!undo));
    await setDone(i.key, undo);
  });
  return row;
}

async function setDone(key, undo) {
  try {
    const result = await api("/api/done", { key, undo });
    if (undo) toast(t("undone"));
    else toast(t("done"), { label: t("undo"), run: () => setDone(result.key, true) });
    setTimeout(refresh, undo ? 0 : 450); // let the tick finish drawing
  } catch (e) { toast(errorText(e)); refresh(); }
}

function todoList() {
  const items = lineItems();
  const open = items.filter((i) => !i.done).sort(byDue);
  const done = items.filter((i) => i.done === board.today);
  return h("section", {}, h("h2", {}, t("todo"), " ", h("small", {}, t("commitments", { n: board.status.active_commitments, cap: board.cap }))),
    open.length + done.length ? h("ul", { class: "todo" }, open.map((i) => todoRow(i)), done.map((i) => todoRow(i))) : h("p", { class: "empty" }, t("nothingTodo")));
}

function decideList() {
  const next = board.batch.map((id) => board.undecided.find((i) => i.id === id));
  return h("section", {}, h("h2", {}, t("nextToDecide"), " ", h("small", {}, t("waiting", { n: undecidedNow().length }))),
    next.length ? [h("ul", { class: "queue" }, next.map((i) => h("li", {}, h("button", { onclick: () => decideOne(i) },
      h("span", { dir: "auto" }, i.text), h("small", {}, i.due ? shortDate(i.due) : t("noDate")))))),
    h("button", { class: "main-action", onclick: openDecide }, t("decideN", { n: next.length }))] : h("p", { class: "empty" }, t("nothingWaiting")));
}

function todayScreen() {
  const start = weekStart();
  const strip = [...Array(7).keys()].map((n) => {
    const d = addDays(start, n);
    const day = iso(d);
    const due = lineItems().filter((i) => i.due === day && !i.done);
    const open = board.undecided.filter((i) => i.due === day && day >= board.today);
    return h("a", { href: "#week", class: day === board.today ? "is-today" : null, "aria-label": longDate(d) }, h("span", {}, format(d, { weekday: "narrow" })),
      h("b", {}, format(d, { day: "numeric" })), h("i", {}, due.slice(0, 2).map((i) => h("u", { vars: { "--hue": laneHue(i.lane) } })),
        open.length ? h("u", { class: "ring" }) : null));
  });
  return h("section", {}, h("h1", {}, longDate(board.today)), h("div", { class: "days" }, strip), todoList(),
    h("div", { class: "thumb" }, h("a", { class: "main-action", href: "#capture" }, t("capture")),
      board.batch.length ? h("button", { class: "second-action", onclick: openDecide }, t("decideN", { n: board.batch.length })) : null));
}

// ---------------------------------------------------------------- lanes, let go, review, more, phone
function lanesScreen() {
  return h("section", {}, h("h1", {}, t("lanes")), h("div", { class: "lanes" }, board.lanes.map((l) => {
    const items = l.items.map((i) => ({ ...i, lane: l.id }));
    const open = items.filter((i) => !i.done).sort(byDue);
    const done = items.filter((i) => i.done);
    return h("section", { vars: { "--hue": laneHue(l.id) } }, h("h2", {}, l.title),
      open.length ? h("ul", { class: "todo" }, open.map((i) => todoRow(i, false))) : h("p", { class: "empty" }, t("lanesEmpty")),
      done.length ? h("details", {}, h("summary", {}, t("doneRecently", { n: done.length })), h("ul", { class: "plain" }, done.map((i) =>
        h("li", {}, h("span", { dir: "auto" }, i.text), h("small", {}, shortDate(i.done)))))) : null);
  })));
}

function letgoScreen() {
  const group = (kind, detail, action) => h("section", {}, h("h2", {}, t(kind), " ", h("small", {}, t(`${kind}Note`))),
    extra[kind]?.length ? h("ul", { class: "plain" }, [...extra[kind]].reverse().map((i) => h("li", {}, h("span", { dir: "auto" }, i.text), h("small", { dir: "auto" }, detail(i)),
      action ? action(i) : null))) : h("p", { class: "empty" }, t("letgoEmpty")));
  return h("section", {}, h("h1", {}, t("letgo")), h("div", { class: "lanes" },
    group("parked", (i) => (i.revisit ? t("parkedUntil", { date: shortDate(i.revisit) }) : ""),
      (i) => h("button", { class: "chip", onclick: () => decideOne(i) }, t("decideNow"))),
    group("dropped", (i) => i.reason || ""), group("missed", (i) => (i.due ? t("wasDue", { date: shortDate(i.due) }) : ""))));
}

function reviewScreen() {
  const { flow, week } = extra;
  if (!flow) return h("section");
  const now = flow[flow.length - 1];
  const change = now.arrived - now.decided - now.expired;
  const title = change > 0 ? t("pileGrew", { n: change }) : change < 0 ? t("pileShrank", { n: -change }) : t("pileSame");
  const list = (items) => (items.length ? h("ul", { class: "plain" }, items.map((x) => h("li", {}, x))) : h("p", { class: "empty" }, t("letNothing")));
  const letGo = week.intentionally_missed.map((line) => {
    const [kind, ...text] = line.split(": ");
    return [h("span", { dir: "auto" }, text.join(": ")), h("small", {}, t(kind === "dropped" ? "droppedItem" : "missedItem"))];
  });
  const long = lineItems().filter((i) => !i.done && i.age_days > 21).sort((a, b) => b.age_days - a.age_days);
  return h("section", {}, h("h1", {}, title), h("p", { class: "lead" }, t("pileHelp")),
    h("table", {}, h("thead", {}, h("tr", {}, ["weekOf", "arrived", "decidedCol", "expiredCol"].map((k) => h("th", { scope: "col" }, t(k))))),
      h("tbody", {}, [...flow].reverse().map((r) => h("tr", {}, h("th", { scope: "row" }, format(r.week_start, { day: "numeric", month: "short" })),
        h("td", {}, r.arrived), h("td", {}, r.decided), h("td", {}, r.expired))))),
    h("div", { class: "two" }, h("section", {}, h("h2", {}, t("thisWeekLet")), list(letGo)),
      long.length ? h("section", {}, h("h2", {}, t("stillOpen")), list(long.map((i) => [h("span", { dir: "auto" }, i.text), h("small", {}, t("openDays", { n: i.age_days }))]))) : null),
    hosted ? null : h("p", { class: "lead" }, t("reviewHelp"))); // it needs a computer
}

const moreScreen = () => h("section", {}, h("h1", {}, t("more")), h("nav", { class: "big-links" }, navLink("lanes", t("lanes")), navLink("letgo", t("letgo")),
  navLink("review", t("review")), onComputer ? navLink("phone", t("phone")) : null, accountLink(null)),
board.main_goal ? h("div", { class: "goal" }, h("strong", {}, t("mainGoal")), h("p", { dir: "auto" }, board.main_goal)) : null, signature());

function phoneScreen() {
  const p = extra.phone;
  if (!p) return h("section");
  const act = (what, message) => async () => {
    try { extra.phone = await api(`/api/phone/${what}`, {}); if (message) toast(message); render(); } catch (e) { toast(errorText(e)); }
  };
  const unpair = p.paired ? [h("p", { class: "lead" }, t("pairedPhones", { n: p.paired })),
    h("button", { class: "second-action", onclick: act("forget", t("unpaired")) }, t("unpair"))] : null;
  if (!p.on) return h("section", {}, h("h1", {}, t("phoneOff")), h("p", { class: "lead" }, t("phoneOffBody")), unpair);
  return h("section", {}, h("h1", {}, t("phoneOn")), h("p", { class: "address", dir: "ltr" }, p.url),
    p.code ? [h("p", { class: "code", dir: "ltr" }, p.code), h("p", { class: "lead" }, t("codeHelp"))] : null,
    h("button", { class: "main-action", onclick: act("code") }, t("newCode")), unpair);
}

// ---------------------------------------------------------------- decide
let queue = [];
let at = 0;
let questions = null;

async function openDecide() {
  try {
    const { moved } = await api("/api/radar/sweep", {}); // same first step as /triage
    if (moved.length) { await refresh(); }
    queue = board.batch.map((id) => board.undecided.find((i) => i.id === id));
    at = 0;
    await openPanel();
    if (moved.length) toast(t("expired", { n: moved.length }));
  } catch (e) { toast(errorText(e)); }
}

async function decideOne(item) {
  queue = [item];
  at = 0;
  try { await openPanel(); } catch (e) { toast(errorText(e)); }
}

async function openPanel() {
  questions ??= (await api("/api/fit")).questions.slice(0, 3);
  if (!panel.open) panel.showModal();
  showItem();
}

function fillPanel(...content) {
  const close = h("button", { class: "chip", onclick: () => panel.close() }, t("close"));
  const box = h("div", { class: "card" }, content);
  panel.replaceChildren(h("header", {}, h("span", {}, queue.length > 1 && at < queue.length ? t("count", { n: at + 1, total: queue.length }) : ""), close), box, toastBox);
}

function showItem() {
  if (at >= queue.length) return showEnd();
  const i = queue[at];
  const left = i.due ? daysBetween(board.today, i.due) : null;
  const waited = i.age_days ?? daysBetween(i.captured, board.today);
  const when = i.due
    ? [h("strong", {}, left === 0 ? t("closesToday") : left > 0 ? t("closes", { date: longDate(i.due) }) : t("wasDue", { date: longDate(i.due) })),
      left > 0 ? `, ${left === 1 ? t("tomorrow") : t("inDays", { n: left })}` : ""]
    : [h("strong", {}, t("noDeadline")), `, ${waited ? t("waitedDays", { n: waited }) : t("capturedToday")}`];
  const step = h("div", { class: "step" });
  const verdict = (name, key, build) => h("button", { class: `verdict ${name}`, "aria-pressed": "false", "data-key": key, onclick: (event) => {
    for (const b of panel.querySelectorAll(".verdict")) b.setAttribute("aria-pressed", String(b === event.currentTarget));
    step.replaceChildren(...build(i));
    step.querySelector("button, input")?.focus();
    step.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  } }, h("strong", {}, t(name)), h("span", {}, t(`${name}Hint`)), h("kbd", { "aria-hidden": "true" }, key));
  fillPanel(h("h2", { id: "panel-title", dir: "auto", tabindex: "-1" }, i.text), h("p", { class: "when" }, when),
    /^https?:\/\//.test(i.link || "") ? h("a", { href: i.link, target: "_blank", rel: "noopener noreferrer", class: "link" }, t("open"), " ", h("span", { dir: "ltr" }, new URL(i.link).hostname)) : null,
    i.ask_again ? h("p", { class: "still" }, t("stillWant", { n: waited }))
      : questions.length ? h("div", { class: "questions" }, h("h3", {}, t("before")), h("ul", {}, questions.map((q) => h("li", { dir: "auto" }, document.documentElement.lang === "ar" ? arabicQuestions[q] ?? q : q)))) : null,
    h("div", { class: "verdicts" }, verdict("do", "1", (x) => laneStep(x, "do")), verdict("schedule", "2", (x) => laneStep(x, "schedule")),
      verdict("park", "3", parkStep), verdict("drop", "4", dropStep)), step);
  if (i.ask_again) panel.querySelector(".verdict.drop").click(); // an old item leaves unless you say otherwise
  else panel.querySelector("#panel-title").focus();
}

function laneStep(item, verdict) {
  return [h("h3", {}, t("whichLane")), h("div", { class: "chips" }, board.lanes.filter((l) => !l.person).map((l) =>
    h("button", { class: "chip lane", vars: { "--hue": laneHue(l.id) },
      onclick: () => apply({ id: item.id, verdict, lane: l.id }, item, t(verdict === "do" ? "saidDo" : "saidSchedule", { lane: l.title })) }, l.title)))];
}

function parkStep(item) {
  const go = (day) => apply({ id: item.id, verdict: "park", revisit: day }, item, t("saidPark", { date: shortDate(day) }));
  const later = (n) => iso(addDays(parse(board.today), n));
  const pick = h("input", { type: "date", min: later(1), id: "park-date" });
  return [h("h3", {}, t("lookWhen")), h("div", { class: "chips" }, [["inWeek", 7], ["in2Weeks", 14], ["inMonth", 30]].map(([k, n]) =>
    h("button", { class: "chip", onclick: () => go(later(n)) }, t(k)))),
  h("form", { class: "own", onsubmit: (e) => { e.preventDefault(); if (pick.value) go(pick.value); } }, h("label", { for: "park-date" }, t("pickDate")), pick, h("button", { class: "chip" }, t("park")))];
}

function dropStep(item) {
  const go = (reason) => apply({ id: item.id, verdict: "drop", reason }, item, t("saidDrop"));
  const own = h("input", { id: "drop-reason", maxlength: "200", dir: "auto", autocomplete: "off" });
  return [h("h3", {}, t("whyDrop")), h("div", { class: "chips" }, ["reasonGoal", "reasonTerm", "reasonOthers"].map((k) =>
    h("button", { class: "chip", onclick: () => go(t(k)) }, t(k)))),
  h("form", { class: "own", onsubmit: (e) => { e.preventDefault(); if (own.value.trim()) go(own.value); } }, h("label", { for: "drop-reason" }, t("otherReason")), own, h("button", { class: "chip" }, t("drop")))];
}

let applying = false;
async function apply(entry, item, message) {
  if (applying) return;
  applying = true;
  try {
    await api("/api/triage/apply", { batch: [entry] });
    panel.querySelector(".card").classList.add("leaving");
    await Promise.all([refresh(), new Promise((r) => setTimeout(r, 180))]);
    at += 1;
    if (queue.length === 1) panel.close(); else showItem();
    toast(message);
  } catch (e) {
    if (e.code === "cap_reached") showTradeoff(entry, item, message, e.details);
    else { toast(errorText(e)); if (e.code === "not_found") { await refresh(); at += 1; showItem(); } }
  } finally { applying = false; }
}

function showTradeoff(entry, item, message, { active, cap }) {
  const give = (id, action) => () => apply({ ...entry, tradeoff: { id, action,
    ...(action === "park" ? { revisit: iso(addDays(parse(board.today), 14)) } : { reason: t("madeRoom", { text: item.text }) }) } }, item, message);
  fillPanel(h("h2", { id: "panel-title", tabindex: "-1" }, t("capTitle", { n: active.length, cap })), h("p", { class: "when" }, t("capBody", { text: item.text })),
    h("ul", { class: "plain tradeoff" }, active.map((a) => h("li", {}, h("span", { dir: "auto" }, a.text), h("small", {}, laneOf(a.lane)?.title || a.lane),
      h("div", { class: "chips" }, h("button", { class: "chip", onclick: give(a.id, "park") }, t("pause")), h("button", { class: "chip", onclick: give(a.id, "drop") }, t("drop")))))),
    h("button", { class: "second-action", onclick: showItem }, t("back")));
  panel.querySelector("#panel-title").focus();
}

function showEnd() {
  const left = undecidedNow().length;
  fillPanel(h("h2", { id: "panel-title", tabindex: "-1" }, left ? t("enough") : t("allDecided")), left ? h("p", { class: "when" }, t("enoughBody", { n: left })) : null,
    h("div", { class: "chips end" }, h("button", { class: "main-action", onclick: () => panel.close() }, t("finish")),
      left ? h("button", { class: "second-action", onclick: openDecide }, t("decideMore")) : null));
  panel.querySelector("#panel-title").focus();
}

// ---------------------------------------------------------------- events
panel.addEventListener("close", () => document.body.append(toastBox));
panel.addEventListener("click", (e) => { if (e.target === panel) panel.close(); });
const NEEDS = { letgo: "parked", review: "flow", phone: "phone" }; // what these screens have to fetch first
addEventListener("hashchange", () => {
  const need = NEEDS[route()];
  if (!board || (need && !extra[need])) { scrollTo(0, 0); return refresh(); }
  const show = () => { scrollTo(0, 0); render(); };
  if (document.startViewTransition && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    const turn = document.startViewTransition(show);
    for (const step of [turn.ready, turn.finished, turn.updateCallbackDone]) step.catch(() => {}); // skipped when the next tap comes first
    turn.updateCallbackDone.then(() => refresh(true));
  } else { show(); refresh(true); }
});
small.addEventListener("change", () => board && render());
document.addEventListener("visibilitychange", () => { if (!document.hidden && board && !panel.open) refresh(true); });
addEventListener("keydown", (e) => {
  if (!board || e.ctrlKey || e.metaKey || e.altKey || e.target.closest("input, textarea")) return;
  if (panel.open) return panel.querySelector(`.verdict[data-key="${CSS.escape(e.key)}"]`)?.click();
  if (e.key === "c") { e.preventDefault(); document.getElementById("capture-text")?.focus(); }
  if (e.key === "d") openDecide();
});
document.body.classList.add("first"); // the one entrance: bars draw from the day a task began
await refresh();
setTimeout(() => document.body.classList.remove("first"), 1600);
