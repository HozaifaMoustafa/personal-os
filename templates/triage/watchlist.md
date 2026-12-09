> **{{ t.brief_what }}:** {{ t.briefs.triage_watchlist.what }}
> **{{ t.brief_need }}:** {{ t.briefs.triage_watchlist.need }}
> **{{ t.brief_when }}:** {{ t.briefs.triage_watchlist.when }}

# Watchlist

Sources you follow. **Digest rule:** a digest from these sources never shows more than **{{ digest_max_items }}** items. The rest are counted, not listed.
Without connectors, paste a source's content into the chat and say `/digest <source id>`. HQ picks at most {{ digest_max_items }} items worth capturing, and only you decide what gets captured.

| id | Source | Type | Where (URL or place) | Check every | Last checked |
|---|---|---|---|---|---|
{{ seed_rows }}
