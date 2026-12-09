> **{{ t.brief_what }}:** {{ t.briefs.triage_capture_inbox.what }}
> **{{ t.brief_need }}:** {{ t.briefs.triage_capture_inbox.need }}
> **{{ t.brief_when }}:** {{ t.briefs.triage_capture_inbox.when }}

# Capture inbox

Format: `- [YYYY-MM-DD . from user] <text> [due YYYY-MM-DD] [link URL] [id abc123]`
Capture: `python tools/capture.py "what arrived, due friday"` or /capture. Decide: /triage.

## Captured
{{ seed_lines }}
