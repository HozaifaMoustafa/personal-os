> **What it is:** Ways to capture something in a few seconds from anywhere on your computer.
> **What I need from you:** Pick one. Replace the example path with the path to your own workspace.
> **By when:** Once you notice you are not capturing things because it takes too long.

# Capture shortcuts

All of these run `tools/capture.py`, which adds one line to your capture inbox. Nothing is sent anywhere. If `python3` is not found on your system, use `python`.

## A short terminal command

**macOS and Linux (bash or zsh).** Add this to `~/.zshrc` or `~/.bashrc`, then open a new terminal:

```bash
cap() { python3 "$HOME/personal-os/tools/capture.py" "$@"; }
```

**Windows (PowerShell).** Run `notepad $PROFILE`, add this line, then open a new window:

```powershell
function cap { python "$HOME\personal-os\tools\capture.py" @args }
```

Then, from any folder:

```bash
cap "Career fair on 14 January www.example.org/fair"
cap "ورشة عمل" --deadline 2027-01-14
```

Keep the quotes: without them, the shell may treat characters such as `&`, `?` or `'` as its own.

## A hotkey

**macOS.** In the Shortcuts app, create a shortcut with two actions:

1. *Ask for Input* (text).
2. *Run Shell Script*, with the input passed **to stdin**: `python3 "$HOME/personal-os/tools/capture.py" -`

Then set a keyboard shortcut in its details.

**Windows.** Right-click the desktop, choose *New > Shortcut*, and enter this as the location:

```text
powershell -NoProfile -Command "python \"$HOME\personal-os\tools\capture.py\" (Read-Host 'Capture')"
```

Then open the shortcut's *Properties* and set a *Shortcut key*, for example Ctrl+Alt+C.

**Linux (needs `zenity`).** In your desktop's keyboard settings, add a custom shortcut with this command:

```bash
sh -c 'zenity --entry --title=Capture --text="What arrived?" | python3 "$HOME/personal-os/tools/capture.py" -'
```

## From your phone

The folder lives on your computer, so collect on the phone and move things over in one go. Keep one note called "Inbox" in any notes app and dictate into it. When you are back at your computer, paste the whole note into Claude Code and say `/capture`. Then clear the note.

## Dates

Phrases such as "friday", "in 2 weeks" and "14 January" are understood in English only. For any other language, add `--deadline YYYY-MM-DD`.
