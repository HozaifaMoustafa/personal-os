> **{{ t.brief_what }}:** {{ t.briefs.triage_capture_inbox.what }}
> **{{ t.brief_need }}:** {{ t.briefs.triage_capture_inbox.need }}
> **{{ t.brief_when }}:** {{ t.briefs.triage_capture_inbox.when }}

# وارد الالتقاط

الصيغة: `- [YYYY-MM-DD . from user] <text> [due YYYY-MM-DD] [link URL] [id abc123]`
الالتقاط: `python tools/capture.py "النص كما هو" --deadline YYYY-MM-DD` أو /capture. القرار: /triage.

## ما تم التقاطه
{{ seed_lines }}
