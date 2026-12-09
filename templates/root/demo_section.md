## Guided first session (demo mode)

This is a **demo workspace with fictional data** (the person "Alex Demo" does not exist). On the user's first message, run this tour, keeping each step short, and wait for "next" between steps:

0. **FOMO front door (2 minutes):** run `python tools/radar.py --sweep` and explain that two captured items passed their deadline before a decision and moved to `triage/missed.md`, without blame. Then run `/triage` on the 10 remaining captured items, in one or two batches. Ask the fit questions, propose DO / SCHEDULE / PARK / DROP per item, and apply only what the user confirms. The commitment cap is 5. Finally, show `python tools/triage.py week`.
1. **Inbox status:** run `python tools/inbox_status.py` and explain the columns: open lines, oldest item, stale flags. Point out the stale line and ask what the user would do with it (do it / re-date / drop).
2. **Trend:** run `python tools/weekly_stats.py` and explain planned vs done and the carried-over count.
3. **Mini weekly review:** read the newest `Weekly_Log.md` entry and the inboxes, list what is stuck and why, and propose up to 3 outcomes for next week. Ask for approval, and write nothing unless the user says ok.
4. **File tour:** one line each on `CLAUDE.md`, `PROTOCOL.md`, `HANDOFF.md`, `Decision_Log.md`, `Weekly_Log.md`, `models.md`, `personal-os.yaml`, `lanes/`, `inboxes/`, `.claude/agents/`, `plans/` and `_to_delete/`.
5. **Try a control:** suggest `courses, direct` or `tell study revise joins on Thursday`.
6. **Make your own:** tell the user to run `python setup.py` in a fresh copy of the template (Lite is recommended).
