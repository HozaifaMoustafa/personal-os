---
title: personal-os
status: Version 0.3.0. Newest: a web page in English and Arabic, with optional phone access
building: true
summary: More arrives than a student can decide about: courses, deadlines, events, trends. personal-os collects it in one place and helps you do, schedule, park or drop each item, in plain files on your own computer. Works in English and Arabic.
stack: [Python, JavaScript, HTML, CSS, Markdown, YAML, Claude Code, Git, GitHub Actions, pytest]
updated: 2026-12-29
---

## Done

- **Phase 1:** the workspace generator, the main chat's routing rules, the weekly loop and a write guard.
- **Phase 2:** student and graduate profiles, six tracks, and schema checks for every data file.
- **Phase 3:** shared lanes, adding a lane, and switching profile without losing notes.
- **Phase 3.5:** capture, triage, the commitment cap and the deadline radar.
- **Phase 4:** seven optional connectors that read or draft, and never send.
- **Phase 5:** an optional people layer for mentors, supervisors and teammates.
- **Phase 6:** a safe update tool, Arabic notes, guides and a monthly system review.
- **After phase 6:** the web page, phone access and the visual identity.
- **Trial:** a website version for people who only have a phone, with Google sign-in and a separate workspace each. Invited people only. Its maker has used it on a real Android phone.

| What | Number | How it was counted |
|---|---|---|
| Automated tests | 640 | `python -m pytest --collect-only -q` |
| Command-line tools | 15 | Python files in `tools/` whose name does not start with `_` |
| Claude Code skills | 15 | folders in `.claude/skills/` |
| Tracks | 7 | YAML files in `tracks/` |
| Lane types | 11 | YAML files in `lane_types/` |
| Profiles | 3 | YAML files in `profiles/` |
| Connectors | 7 | YAML files in `connectors/` |
| Note languages | 2 | folders in `templates/locales/` |

## Now

- TO CONFIRM

## Next

- TO CONFIRM

## Identity

- **Idea:** A P drawn in one line, like a lane, around a yellow dot: the one thing you are deciding on now.
- **Mark:** [brand/mark.svg](brand/mark.svg)
- **Background:** `#f4f8f7`
- **Main:** `#0c5c63`
- **Second:** `#ffd84a`
- **Text:** `#15323a`
- **Font:** Rubik, for Latin and Arabic letters (SIL Open Font License 1.1)

## For the portfolio

### The question

When more arrives than you can decide about, how do you choose what to skip on purpose and stop worrying about it?

### The data

- It stores captured items, decisions with their reasons, open work for each lane, and weekly reviews.
- Everything is plain Markdown and YAML in one folder on the user's computer. There is no database and no account. (The website trial is separate: it needs both.)
- Notes are left out of git by default. The tools and the page make no outbound network calls.

### The method

- **Capture:** one line, no decision, so nothing is lost while you are busy.
- **Triage:** each item gets one answer: do, schedule, park or drop. The worry comes from not having decided.
- **Cap:** 5 active commitments by default. Above it, saying yes means choosing what to pause or drop.
- **Radar:** shows what is due soon. An undecided item whose deadline passes is recorded as missed, without blame.
- **Weekly loop:** compares the plan with what happened, and lists what was let go.

### What shipped

- 15 command-line tools that work without Claude, and 15 Claude Code skills that guide the same steps.
- A web page to see the week, decide on 5 items at a time, and review what was let go. It works with a keyboard and at phone size.
- Optional phone access, off by default, with one-time pairing codes. It was tested with a simulated connection, and not yet on a real phone.
- Notes and the web page in English and Arabic, with a right-to-left layout.
- 640 tests that run on Linux, macOS and Windows, with Python 3.10 and 3.13.

### My part

I designed personal-os: the problem, the rules (one inbox, four choices, a cap on commitments, nothing sent without my word), the lanes and how the web page should feel. I built it with Claude Code: I decide, review and test, and it writes code with me.

### Three design decisions

1. **Capturing and deciding are separate.** Saving something must cost nothing, or it does not get saved. Deciding needs attention, so it happens later, in small batches.
2. **The cap is enforced in code, not suggested.** The tool stops and asks what to pause or drop, and records the choice. A limit that is easy to ignore would not protect anyone's time.
3. **One set of rules for every way in.** The command line, Claude Code and the web page use the same Python functions, so the cap and the records cannot differ between them.

### Screenshots

- [.github/assets/week.png](.github/assets/week.png): the week, with tasks as bars up to their deadline
- [.github/assets/decide.png](.github/assets/decide.png): deciding on one item
- [.github/assets/phone.png](.github/assets/phone.png): today, capture and decide at phone size

All three show fictional demo data only.
