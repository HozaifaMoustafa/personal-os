> **{{ t.brief_what }}:** {{ t.briefs.triage_watchlist.what }}
> **{{ t.brief_need }}:** {{ t.briefs.triage_watchlist.need }}
> **{{ t.brief_when }}:** {{ t.briefs.triage_watchlist.when }}

# قائمة المتابعة

المصادر التي تتابعها. **قاعدة الملخص:** لا يعرض ملخص هذه المصادر أكثر من **{{ digest_max_items }}** بنود أبدًا. الباقي يُحصى ولا يُسرد.
من دون موصلات، الصق محتوى المصدر في المحادثة وقل `/digest <source id>`. يختار المقر {{ digest_max_items }} بنود على الأكثر تستحق الالتقاط، وأنت وحدك تقرر ما يُلتقط.

| id | المصدر · Source | النوع · Type | أين · Where (رابط أو مكان) | المراجعة كل · Check every | آخر مراجعة · Last checked |
|---|---|---|---|---|---|
{{ seed_rows }}
