> **What it is:** How to open the personal-os page on your computer and, if you want, on your phone.
> **What I need from you:** One command for the computer. A one-time setup of about ten minutes for the phone.
> **By when:** Whenever you want it. Every tool also works without the page.

# The web page

## On your computer

```bash
python tools/ui_server.py
```

Open <http://127.0.0.1:8765>. Keep the terminal open while you use the page, and press Ctrl+C to stop it.

| Screen | What you do there |
|---|---|
| **This week** | See tasks as bars from the day you took them on to their deadline, tick them off, and see what closes soon |
| **Decide** | Go through 5 items at a time: Do, Schedule, Park or Drop |
| **Lanes** | See the open work in each lane |
| **Let go** | See what you parked, dropped or missed, and take a parked item up again |
| **Review** | See whether the pile grew or shrank |

Shortcuts: `C` to capture, `D` to decide, `1` to `4` to choose, `Esc` to close.

The page changes the same files as the command line and Claude Code, with the same rules. Writing the weekly review, routing an item to a person, and everything with connectors stay in Claude Code.

## On your phone

Your notes stay on your computer, and the phone reaches them through [Tailscale](https://tailscale.com), a private encrypted connection between your own devices. Your computer has to be on, awake and running the page.

1. Install Tailscale on your computer and your phone, and sign in to the same account on both.
2. In the Tailscale admin page, open **DNS** and turn on **MagicDNS** and **HTTPS Certificates**.
3. On your computer, share the page with your own devices only:

   ```bash
   tailscale serve --bg 8765
   ```

   It prints your computer's private address, for example `https://my-pc.tail1234.ts.net`.
4. Start the page with that name:

   ```bash
   python tools/ui_server.py --phone my-pc.tail1234.ts.net
   ```

5. Open the address on your phone and type the pairing code from the terminal. For another code, open **Use on your phone** on the computer.
6. Optional: use **Add to Home Screen** in the phone's browser. If it asks for a code again there, make a new one.

To stop: `tailscale serve reset` stops sharing (it clears everything you share this way), and `python tools/ui_server.py --forget-phones` unpairs every phone.

**Use `tailscale serve`, never `tailscale funnel`.** Funnel puts a page on the open internet. personal-os refuses those requests.

### What protects your notes

- The server listens on your computer only. Without `--phone`, anything forwarded to it is refused.
- A phone that is not paired gets no notes, even inside your private network.
- A code works once, for 10 minutes, and stops after 5 wrong tries. A paired phone is asked again after 90 days.
- Anyone who can unlock a paired phone can read and change your notes. If you lose it, run `--forget-phones` and remove the device in Tailscale.

### When your computer is off

The page does not load on the phone. Keep a note called "Inbox" on the phone, and capture its lines later: see [capture-shortcuts.md](capture-shortcuts.md).

## The API

The page uses a small JSON API. Every address starts with /api/. To read: `board`, `status`, `triage/status`, `captures`, `fit`, `radar`, `week`, `weekly-trend`, `flow`, `connectors`, `config`, `lanes/<lane>/inbox`, `let-go/<parked|dropped|missed>`, `phone`. To change: `capture`, `capture/preview`, `triage/apply`, `done`, `radar/sweep`, `pair`, `phone/code`, `phone/forget`. Changes need the header `X-Personal-OS-Token`, which the server puts in the page.
