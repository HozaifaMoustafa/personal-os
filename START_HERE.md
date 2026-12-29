> **What it is:** The shortest path from an empty folder to your first useful week.
> **What I need from you:** About 15 minutes for steps 1 to 4. Skip everything else until week 2.
> **By when:** Your first session.

# Start here

You need [Python 3.10 or newer](https://www.python.org/downloads/) and, for the guided parts, [Claude Code](https://code.claude.com/docs/en/overview). There is nothing to install with pip. If `python` is not found, use `python3`.

## 1. Look at the demo (2 minutes, optional)

```bash
python setup.py --demo
cd demo-workspace
claude
```

Say `status`. Everyone in the demo is fictional, so try anything. Run `cd ..` when you are done.

## 2. Make your own workspace (5 minutes)

```bash
python setup.py
```

Press Enter to accept a default. If you are unsure:

| Question | Safe answer |
|---|---|
| Mode | **lite**. You can move to Full later without losing anything. |
| Track | The one closest to your degree or target job. |
| Main goal | One sentence you would be glad to finish this term. |
| Maximum active commitments | **5** |
| Version your notes in git? | **n**, so your notes stay on this computer. |
| Note language | `en`, or `ar` for Arabic notes. |

Setup never overwrites a file that already exists, so running it again is safe.

## 3. Empty your head (5 minutes)

Write down everything that is waiting for you, one line each. Do not decide anything yet.

```bash
python tools/capture.py "Statistics assignment 2, due friday"
python tools/capture.py "Hackathon my friend mentioned, sign-up closes 20 January"
```

In Claude Code, `/capture` does the same and takes a whole pasted list. To capture from anywhere with one key, see [docs/capture-shortcuts.md](docs/capture-shortcuts.md).

## 4. Decide (3 minutes)

Open Claude Code in the folder and say `/triage`. Or run `python tools/ui_server.py`, open <http://127.0.0.1:8765> and choose **Decide**. For each item, choose:

- **DO**: it becomes a commitment in one lane.
- **SCHEDULE**: a commitment for this week.
- **PARK**: look again on a date you pick.
- **DROP**: not doing it, on purpose.

When you reach your cap, you choose what to pause first. That is the point of the system.

## Your first week

| When | Do this |
|---|---|
| Something arrives | Capture it. Do not decide. |
| Start of a session | Say `status`, then pick one lane. |
| Twice a week | `/triage` |
| Your review day | `/weekly` |

Leave connectors, the People layer, extra lanes and Opus off for now. Add one when you miss it, not before.

## If something goes wrong

| You see | Do this |
|---|---|
| `setup error: ...` | The message names the exact field or file. Fix it and run setup again. |
| A date was read wrongly | Capture it again with `--deadline YYYY-MM-DD`, and drop the first one. |
| "personal-os guard: ..." blocked an edit | A lane agent tried to write outside its folder. Ask HQ (the main chat) to make the change. |
| You edited a YAML file and something broke | `python tools/validate_data.py` shows the file and field. |
| The system feels too big | `/system-review`, or just capture and triage for a week. |

## Next

- The rules everything follows: `PROTOCOL.md` in your workspace.
- Get a newer version of the template: `/update-template`.
- Everything else: the [README](https://github.com/HozaifaMoustafa/personal-os#readme).
