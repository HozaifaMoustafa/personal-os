> **{{ t.brief_what }}:** {{ t.briefs.root_models.what }}
> **{{ t.brief_need }}:** {{ t.briefs.root_models.need }}
> **{{ t.brief_when }}:** {{ t.briefs.root_models.when }}

# Models

Opus enabled: **{{ opus_enabled }}** (set `opus_enabled` in `personal-os.yaml`).

| Work | Model | Notes |
|---|---|---|
| Lane agents (default) | sonnet | Every `.claude/agents/<lane>.md` starts with `model: sonnet`. |
| HQ planning | {{ model_hq }} | Opus only when Opus is enabled. |
| Weekly review (`/weekly`) and `/system-review` | {{ model_hq }} | Opus only when Opus is enabled. |
| Escalation: task changes a major commitment, needs a trade-off between options, or spans 3+ lanes | {{ model_escalate }} | If Opus is off, HQ says "this would normally use Opus" and asks. |
| Big execution job | Opus plans → Sonnet executes | Plan saved to `plans/YYYY-MM-DD_<lane>_<topic>.md`, then a new Sonnet agent runs it. |
| User says "use opus" / "use sonnet" | as told | Overrides every row above for that task. |
