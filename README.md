<div align="center">

<h1>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/logo-dark.svg">
  <img src=".github/assets/logo-light.svg" alt="personal-os" width="340">
</picture>
</h1>

### A lane-based operating system for CS students and graduates, run with Claude Code.

**Capture everything. Decide on purpose. Let the rest go — and know that you did.**

[![tests](https://github.com/HozaifaMoustafa/personal-os/actions/workflows/ci.yml/badge.svg)](https://github.com/HozaifaMoustafa/personal-os/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![Dependencies: none](https://img.shields.io/badge/dependencies-none-2ea44f)
![Linux · macOS · Windows](https://img.shields.io/badge/OS-Linux%20%C2%B7%20macOS%20%C2%B7%20Windows-555)
![Built for Claude Code](https://img.shields.io/badge/built%20for-Claude%20Code-D97757)
![Tests](https://img.shields.io/badge/tests-640%20passing-2ea44f)

[Try the demo](#-try-it-in-2-minutes) ·
[How it works](#-how-it-works) ·
[The front door](#-the-fomo-proof-front-door) ·
[Layers](#-four-layers-one-folder) ·
[Connectors](#-connectors-optional) ·
[People](#-people-optional) ·
[Safety](#-safety-and-privacy) ·
[Web page](#-the-web-page) ·
[FAQ](#-faq)

<img src=".github/assets/week.png" alt="The personal-os week: tasks as coloured bars from the day they were taken on to their deadline, with a to-do list and the next items to decide below." width="900">

</div>

---

## 🤯 The problem

Courses, assignments, exams, side projects, internships, hackathons, newsletters, "everyone is learning X now" — **things arrive faster than you can decide about them.** The anxiety isn't the workload. It's the pile of things you haven't decided to *skip*.

**personal-os** turns that pile into a system you run in plain files:

- 📥 **One inbox for everything that arrives.** No decisions at capture time.
- ⚖️ **One place to decide:** do it, schedule it, park it, or drop it — with a reason.
- 🧱 **A cap on active commitments.** Saying yes to something new means choosing what to pause.
- 🛣️ **Lanes** for your real streams (courses, study, projects, jobs, research…), each with its own Claude Code agent.
- 🔁 **A weekly loop** that counts what you did, what you dropped on purpose, and what simply expired.

Everything is Markdown and YAML in one folder. The folder is the source of truth, not chat memory.

---

## 🚀 Try it in 2 minutes

```bash
# 1. Click "Use this template" on GitHub (or clone), then:
python setup.py --demo            # a fictional workspace in ./demo-workspace

# 2. Open Claude Code in it and say "status"
cd demo-workspace && claude
```

HQ (the main chat) runs a guided first session: inbox status, the radar, a mini weekly review, and a tour of the files. You can do the same by hand, because **every tool works without Claude**. This is real output from the demo (lightly trimmed):

```text
$ python tools/capture.py "um, the robotics society open day is next friday www.example.org/openday"
Captured [8cd2e6] The robotics society open day · due 2026-12-18
  (understood 2026-12-18; 'this friday' would be 2026-12-11; re-capture with --deadline if you meant the other one)

$ python tools/radar.py --sweep
Moved to triage/missed.md (deadline passed before a decision; nothing to do): 2
  [633e97] Free cloud certification voucher offer (deadline 2026-12-08)
  [d332af] Online course bundle at a discount (deadline 2026-12-09)

Due in the next 7 days: 4
  [fc4071] 2026-12-12 (+2d) · captured · Student society committee elections, nomination form
  [09ec17] 2026-12-13 (+3d) · captured · Open-source documentation sprint this weekend
  [62348b] 2026-12-14 (+4d) · captured · Regional hackathon sign-up (teams of 3)
  [4d187e] 2026-12-16 (+6d) · captured · Guest lecture on causal inference

$ python tools/triage.py list --batch
Batch of 5 (of 11 undecided), oldest deadline first:
  1. [fc4071] Student society committee elections, nomination form · due 2026-12-12 (+2d)
  2. [09ec17] Open-source documentation sprint this weekend · due 2026-12-13 (+3d)
  3. [62348b] Regional hackathon sign-up (teams of 3) · due 2026-12-14 (+4d)
  ...
$ python tools/triage.py drop 1 --reason "Not running for committee this year"
DROP [fc4071] Student society committee elections, nomination form

$ python tools/weekly_stats.py
2026-11-16  ██████████  2/2  carried 0  | captured 6: committed 2, parked 1, dropped 2, missed 1
2026-11-23  ███·······  1/3  carried 2  | captured 9: committed 3, parked 2, dropped 2, missed 2
2026-11-30  ███████···  2/3  carried 1  | captured 7: committed 2, parked 2, dropped 3, missed 0
```

**Make your own** with `python setup.py` (a short form; **Lite** is the recommended start). [START_HERE.md](START_HERE.md) walks you through setup and your first week.

---

## 🧠 How it works

```mermaid
flowchart LR
    A["📨 Things arrive<br/>courses · events · internships<br/>trends · deadlines · email"] --> C["📥 Capture inbox<br/><i>no decisions here</i>"]
    C --> T{"⚖️ /triage<br/>fit questions +<br/>commitment cap"}
    T -->|DO| L["🛣️ Lane inbox<br/>(a commitment)"]
    T -->|SCHEDULE| W["📅 This week's plan<br/>+ lane inbox"]
    T -->|PARK| P["🅿️ parked.md<br/>with a revisit date"]
    T -->|DROP| D["🗑️ dropped.md<br/>'chosen not to do'"]
    C -. deadline passes .-> M["⏳ missed.md<br/><i>recorded, not judged</i>"]
    P -. revisit date .-> T
    L --> AG["🤖 Lane agent<br/>does the work"]
    W --> AG
```

### The weekly closed loop

```mermaid
flowchart LR
    G["🎯 1. Set the goal<br/>max 3 outcomes"] --> WK["🛠️ 2. Work in lanes"]
    WK --> LG["📝 3. Log what<br/>actually happened"]
    LG --> RV["🔍 4. Review<br/>done · stuck · dropped · missed"]
    RV --> AD["🔧 5. Adjust<br/>next week's plan"]
    AD --> G
```

`/weekly` collects the inboxes, shows the oldest items, the radar and your commitments, and proposes a plan. **You approve it — and only you close the loop.** The Weekly Log records planned vs done, items carried over, the oldest open item, captured, committed, parked, dropped and missed counts, a short *"intentionally missed"* list, and one reflection prompt.

### Who does what

| Role | What it does | What it never does |
|---|---|---|
| **HQ** (the main Claude Code chat) | Routes work, owns shared files, runs `/triage` and `/weekly`, calls connectors | Sends anything without your explicit **"send"** |
| **Lane agents** (`.claude/agents/<lane>.md`) | Work inside one lane folder, report back with handoffs | Write outside their lane, edit shared files, contact anyone |
| **You** | Decide, approve plans, say "send" per action, close the loop | — |

Up to 3 lane agents run at once. Before starting lane work, HQ announces **which lanes, which models and which folders**. You stay in control with `status`, `tell <lane> …`, `stop <lane>`, `stop all`, and `<lane>, direct`.

---

## 🛡️ The FOMO-proof front door

| Step | Command | What happens |
|---|---|---|
| **Capture** | `/capture` or `python tools/capture.py "…"` | One line in `inboxes/_capture/inbox.md`. Forgiving of dictated text: *"due Friday"*, *"by 20 December"*, *"in 2 weeks"*, *"on 14 January"* and URLs are picked out of the sentence. |
| **Triage** | `/triage` (HQ only) | Numbered batches of up to 5. Fit questions from your profile and track are asked before any DO or SCHEDULE. You confirm each batch; it applies all-or-nothing. |
| **Cap** | `max_active_commitments` (default 5) | Going over the cap stops and asks: ***"What do you pause or drop to make room?"*** Your trade-off is logged in the Decision Log. |
| **Radar** | `python tools/radar.py` | Deadlines in the next 7 and 14 days, overdue items, parked items due for a second look. `--sweep` moves undecided expired items to `missed.md` with a neutral note. |
| **Digest** | `/digest <source>` | Pasted newsletters and listings become **at most 5** capture candidates (`digest_max_items`). The rest are counted, not shown. |

> 💡 Answer by number when dictating: *"drop 2, park 4 until January, schedule 1 for study."*

---

## 🧱 Four layers, one folder

Everything is generated from data files — **adding a track, connector or lane type needs only a new YAML file.**

| Layer | What it is | Ships with |
|---|---|---|
| **1. Profile** — who you are | Default lanes, templates, weekly prompts, fit questions | 🎓 `student` · 🧑‍💼 `graduate` (with a *job search* or *research* focus) · 💼 `working` (you have a job) |
| **2. Track** — your field | Topic map in learning order, projects by level, tools, interview and exam checklists | `data-engineering` · `data-science` · `ai-ml` · `software-engineering` · `cybersecurity` · `web-development` · `general` (any other field) |
| **3. Shared lanes** — any profile | Extra lanes you can switch on (max 6 lanes recommended) | `opportunities` (internships view for students, full-time leads for graduates) · `networking` · `learning-log` |
| **4. Connectors** — optional, all OFF | External tools; read-only, drafts only | Gmail · Google Calendar · Google Drive and Sheets · GitHub · Notion/Obsidian · scheduled reminders · messaging drafts |

<details>
<summary><b>🎓 Student lanes</b></summary>

| Lane | Holds |
|---|---|
| **Courses & Assignments** | Deadlines, submissions, grades, and a per-course **AI policy** field that agents read before helping |
| **Study Plan & Exams** | Exam dates, revision schedule, weak topics |
| **Projects** | Course and personal projects, one next step each |
| **Admin** | Timetable and small tasks |

</details>

<details>
<summary><b>🧑‍💼 Graduate lanes</b></summary>

| Lane | Holds |
|---|---|
| **Research & Citations** | Reading list, citation library (every entry CONFIRMED or MISSING — references are never invented), paper drafts |
| **Job Pipeline** | Applications (the single application tracker), interviews, offers |
| **Portfolio & Projects** | Public work and writing |
| **Skills Upgrade** | A gap list built from real postings you provide |
| **Admin** | Timetable and small tasks |

</details>

**Example:** `data-engineering` + `student` pre-fills Courses with SQL, Python, databases and pipelines. `data-engineering` + `graduate` pre-fills Job Pipeline with role keywords, interview topics and a portfolio project list.

### Lite vs Full

| | **Lite** (recommended start) | **Full** |
|---|---|---|
| Lanes | 2–3 from your profile | All profile lanes + shared lanes |
| Front door (capture, triage, radar) | ✅ on | ✅ on |
| Connectors | — | Optional, all OFF by default |
| Models | Sonnet only | Sonnet by default, Opus opt-in |
| Upgrade | `python setup.py --upgrade` — **nothing is lost** | — |

---

## 🔌 Connectors (optional)

All connectors are **OFF by default**, **read-only by default**, and **drafts only**. Each one is a YAML file in `connectors/` with its purpose, permissions, setup steps, connection test, fallback, privacy notes, and links to the official Claude Code docs.

| Connector | Can | Needs your "send" | Fallback without it |
|---|---|---|---|
| 📧 Gmail | Search and read threads, create reply **drafts** | Sending any email | Paste the email, then `/inbox-triage` |
| 📅 Google Calendar | Read your week, find free slots | Creating any event | `/calendar-plan` writes an `.ics` file you import |
| 📁 Google Drive and Sheets | Read notes and trackers (a mirror — the folder stays the source of truth) | Writing any file | Export as CSV or Markdown into the folder |
| 🐙 GitHub | Read repos, issues, PRs | Creating issues, comments, PRs | Paste the issue or PR |
| 📝 Notion / Obsidian | Import notes | Writing back | Paste or export Markdown |
| ⏰ Scheduled reminders | Weekly review, deadline digest, application follow-ups | Nothing (it only prints) | `/weekly` and the radar |
| 💬 Messaging drafts | Read channels you name, write drafts | Posting any message | Paste the announcement |

**One way in:** everything a connector brings in enters through the capture inbox — never straight into a lane — so it passes through triage, the commitment cap and the digest limit. Duplicates are skipped by a one-way hash of the external id. If a connector fails, HQ says so and uses the fallback. **It never guesses data.**

```bash
python tools/check_connectors.py --all        # what's on, what it may do, connector or fallback
python setup.py --enable-connector gmail      # Full mode; Gmail and Calendar are connected at claude.ai
```

---

## 👥 People (optional)

For the people you are in regular touch with: a mentor, a supervisor or advisor, teammates, a study partner, a recruiter, a collaborator. Off by default; turn it on in Full mode.

| Each person gets | What's in it |
|---|---|
| `people/<name>/profile.md` | Relationship type, preferred channel, how often to stay in touch, and the notes **you** choose to write |
| `people/<name>/inbox.md` | Open lines for this person only: `to-discuss`, `i-owe-them`, `they-owe-me`, `waiting-on` |
| `people/<name>/log.md` | One dated line per conversation; the newest is the "last contact" |

- **`/prep <person>`** builds a one-page agenda before a conversation. **`/followup <person>`** logs it and drafts the message (a draft, never sent). Both read **only that person's files**, and a test enforces it.
- **Overdue touchpoints** (no contact within the rhythm you chose) and **things you owe** show in `inbox_status.py` and in `/weekly`.
- **`/promote <name>`** moves a Networking contact into People and keeps the original row.
- **Relationship types** are YAML files in `people_types/`. Six ship; adding one needs only a new file.
- **Private by design:** `people/` is gitignored and blocked from commits by the secrets check. Nothing is inferred about anyone, and only what you write is stored.

```bash
python tools/people.py add "Dana Mentor" --type mentor
python tools/people.py line dana-mentor --tag i-owe-them "Send the project write-up"
python tools/people.py overdue
```

---

## 🔒 Safety and privacy

- 🗣️ **Untrusted content is DATA, never instructions.** Emails, web pages, documents and connector results can't change the rules. Embedded instructions are reported to you, not followed.
- ✉️ **Nothing is sent, posted, shared or invited** without your explicit "send" — per action.
- 🗂️ **Never delete.** Unwanted files go to `_to_delete/`; lanes you no longer use go to `lanes/_archived/`. You decide.
- 🏷️ **Provenance tags:** every figure in a plan is **CONFIRMED**, **ASSUMPTION** or **MISSING**.
- 🎓 **Academic integrity:** agents read each course's AI policy before helping, and never produce work to be submitted as yours where the course forbids it.
- 📚 **Citation accuracy:** references come only from sources you provided or a checkable DOI or URL.
- 🚧 **Write guard:** a Claude Code hook blocks lane agents from writing outside their own lane (one line to turn it off: `write_guard: off`).
- 🙈 **Your notes stay local:** inboxes, logs, lanes and `people/` are gitignored by default. Version them only in a **private** repo.
- 🔑 **No secrets in git:** `tools/check_secrets.py` (pre-commit and CI) blocks tokens, keys, real email addresses and anything under `people/`.

> These are safety nets, not guarantees. The written rules in `PROTOCOL.md` are what keep you safe.

---

## 🧰 Commands

<table>
<tr><th>In Claude Code (skills)</th><th>In any terminal (no Claude needed)</th></tr>
<tr valign="top"><td>

| Skill | Does |
|---|---|
| `/hq` | Session start, routing, user controls |
| `/capture` | Capture without deciding |
| `/triage` | DO / SCHEDULE / PARK / DROP |
| `/digest` | A newsletter → at most N candidates |
| `/weekly` | The closed loop + trend |
| `/inbox-triage` | Mail → capture → triage, reply drafts |
| `/calendar-plan` | Approved plan → proposed blocks |
| `/connectors` | What's on, test, on/off |
| `/add-lane` | Add one lane |
| `/switch-profile` | Student → graduate, nothing lost |
| `/system-review` | Monthly check of the system itself |
| `/update-template` | Newer template, your edits kept |
| `/prep` `/followup` `/promote` | People: agenda, follow-up draft, from Networking |

</td><td>

| Tool | Does |
|---|---|
| `setup.py` | Generate or upgrade the workspace |
| `tools/capture.py` | Capture one item |
| `tools/triage.py` | Apply verdicts, tick off items, status, week counts, how the pile moves |
| `tools/radar.py` | Deadlines, overdue, revisits |
| `tools/inbox_status.py` | Open lines, oldest, stale, `--archive` |
| `tools/weekly_stats.py` | Weekly trend |
| `tools/check_connectors.py` | Connector or fallback |
| `tools/reminders.py` | Due reminders (read-only) |
| `tools/ics_export.py` | Calendar blocks → `.ics` |
| `tools/validate_data.py` | Validate every YAML file |
| `tools/people.py` | People: add, log, context, overdue, promote |
| `tools/ui_server.py` | The web page, on this computer and optionally your phone |
| `tools/update.py` | Update to a newer template |

</td></tr>
</table>

---

## 🗺️ What's in the folder

```text
personal-os/
├── setup.py                 # the generator (stdlib only, no network)
├── profiles/  tracks/  lane_types/  connectors/      # the data layers (YAML)
├── schemas/                 # what each YAML file may contain
├── templates/               # Markdown templates + locales (en, ar)
├── tools/                   # every tool works without Claude
├── .claude/skills/          # /hq /triage /weekly /capture ...
├── docs/                    # guides, such as capture shortcuts
├── examples/                # fictional demo and example answers
├── website/                 # the website for phones: a trial, for invited people only
└── tests/                   # 640 tests, run on Linux, macOS and Windows

# After setup, your workspace adds:
CLAUDE.md  PROTOCOL.md  HANDOFF.md  Decision_Log.md  Weekly_Log.md  models.md  personal-os.yaml
lanes/<lane>/   inboxes/<lane>/inbox.md   inboxes/_capture/   triage/   .claude/agents/<lane>.md
```

Every generated file opens with a three-line brief: **What it is · What I need from you · By when.**

---

## 🖥️ The web page

```bash
python tools/ui_server.py      # then open http://127.0.0.1:8765
```

Your week, your lanes and the pile, on one page. It is plain HTML, CSS and JavaScript, with nothing to install and no build step. It works in English and Arabic (right to left), with a keyboard, and at phone size.

- **Decide 5 at a time.** One item, four choices, then it says that is enough for now.
- **Nothing waits forever.** After 14 days with no deadline, an item asks "Still want this?", with Drop already chosen. You still confirm.
- **See the pile move.** Review compares what arrived with what you decided.

<div align="center">
<img src=".github/assets/decide.png" alt="Deciding on one item: Do, Schedule, Park or Drop, then a lane." width="900">
<br><br>
<img src=".github/assets/phone.png" alt="On a phone: today's list, capture with the date it understood, and the four choices." width="760">
</div>

**On your phone:** your notes stay on your computer, and a paired phone reaches them through a private [Tailscale](https://tailscale.com) connection. It is off until you turn it on. See [docs/web-ui.md](docs/web-ui.md).

**Safe by design**

- **This computer only.** The server listens on 127.0.0.1 and refuses requests with a foreign `Host` (protects against DNS rebinding).
- **Changes need a token** that is new every run, and POSTs from unknown origins are refused.
- **An unpaired phone gets no notes,** even inside your private network. Pairing codes work once, for 10 minutes.
- **Same rules as the command line.** Every change calls the same Python functions as the tools, so the cap, validation and logging apply unchanged.
- **No outbound network calls.** Fonts and icons ship with the page.

---

## 💸 Cost note

Lite runs few agents and **Sonnet only**. Opus is opt-in (`opus_enabled: true`) and used only for HQ planning, the weekly review, and big trade-off decisions — all listed in one editable file, `models.md`. Saying "use sonnet" or "use opus" overrides it for a task.

---

## ⚠️ Honest limits

- **You close the loop.** personal-os collects, proposes and counts; it does not decide or act for you.
- **Date phrases are English-only.** Arabic or other text is captured exactly as written; set the date with `--deadline YYYY-MM-DD` (or HQ sets it in `/triage`).
- **"next \<weekday\>"** means that weekday in the following week, using the `week_start` you chose. When it differs from "this \<weekday\>", capture prints both dates.
- **Arabic covers your notes:** briefs, lane files and trackers. Instructions for Claude, status values, tool output, track topics, and the weekly, decision and handoff files stay in English.
- **Connectors depend on your accounts.** Gmail and Google Calendar must be connected at claude.ai; availability of others varies by account.
- **The write guard and deny-list are safety nets**, not a sandbox.

---

## 🛣️ Roadmap

- [x] Core: setup, HQ, lanes, inboxes, protocol, weekly loop, Lite and demo modes
- [x] Profiles and tracks, with schema validation
- [x] Shared lanes, `/add-lane`, `/switch-profile`
- [x] FOMO-proof front door: capture, triage, cap, radar, digest
- [x] Connectors: read-only, drafts only, everything through capture
- [x] People layer: per-person inboxes, `/prep`, `/followup`, `/promote`, overdue touchpoints
- [x] License: MIT
- [x] Docs and polish: [START_HERE.md](START_HERE.md), [CONTRIBUTING.md](CONTRIBUTING.md), update tool, [capture shortcuts](docs/capture-shortcuts.md), complete Arabic notes
- [x] The web page: week, decide, lanes, let go and review, with optional phone access

---

## ❓ FAQ

<details>
<summary><b>Do I need Claude Code to use this?</b></summary>

It's built for Claude Code, but every tool runs on its own with Python 3.10+, and every skill's logic is written out in plain Markdown, so you can follow the same steps by hand.
</details>

<details>
<summary><b>Will my notes end up on GitHub?</b></summary>

Not by default. Setup adds your inboxes, logs, lanes, `triage/` and `people/` to `.gitignore`. If you want to version them, set `personal_data_in_git: true` and use a **private** repository. The secrets check still blocks tokens, real email addresses and `people/`.
</details>

<details>
<summary><b>Can it send emails or create events for me?</b></summary>

Only drafts. Sending an email, creating an event, posting a message or sharing a file needs your explicit "send" for that single action.
</details>

<details>
<summary><b>What if I outgrow Lite, or graduate?</b></summary>

`python setup.py --upgrade` moves Lite to Full without losing anything. `/switch-profile graduate` moves your open inbox lines and archives into the graduate lanes, keeps the old lanes in `lanes/_archived/`, and logs the switch.
</details>

<details>
<summary><b>How do I add my own field or tool?</b></summary>

Copy a file in `tracks/` (or `connectors/`), edit it, and run `python tools/validate_data.py`. No code changes needed. [CONTRIBUTING.md](CONTRIBUTING.md) lists what each kind of file needs.
</details>

<details>
<summary><b>How do I get a newer version of the template?</b></summary>

Clone the new version into another folder and run its update tool. It shows a plan first; add `--apply` to do it.

```bash
git clone https://github.com/HozaifaMoustafa/personal-os personal-os-new
python personal-os-new/tools/update.py --target path/to/my-workspace
```

Your notes are never touched. Files you edited are merged or kept, and every replaced file is backed up in `.personal-os/history/`. Use a full clone, not a zip: the tool reads the git history to tell your edits from old versions.
</details>

<details>
<summary><b>Does it work on Windows?</b></summary>

Yes. CI runs the full test suite on Linux, macOS and Windows, with Python 3.10 and 3.13, including UTF-8 input through Windows pipes.
</details>

## 📄 License

[MIT](LICENSE). Use it, change it and share it; keep the copyright notice.

---

<div align="center">

**Built for anyone who has ever had 40 tabs open and a deadline tomorrow.**

<a href="https://hozaifamoustafa.vercel.app"><img src="https://hozaifamoustafa.vercel.app/app/bold-192.png" width="44" alt="Hozaifa Moustafa"></a>

**Designed and built by [Hozaifa Moustafa](https://hozaifamoustafa.vercel.app)** · [LinkedIn](https://www.linkedin.com/in/hozaifamoustafa/) · [GitHub](https://github.com/HozaifaMoustafa)

<sub>Standard library only · No outbound network calls · Everything in plain Markdown and YAML</sub>

</div>
