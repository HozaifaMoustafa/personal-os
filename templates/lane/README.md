> **{{ t.brief_what }}:** {{ t.briefs.lane_README.what }}
> **{{ t.brief_need }}:** {{ t.briefs.lane_README.need }}
> **{{ t.brief_when }}:** {{ t.briefs.lane_README.when }}

# {{ lane.name }}

{{ lane.purpose }}{{ lane.view_note }}

- Inbox (HQ writes it): `inboxes/{{ lane.id }}/inbox.md`
- Agent: `.claude/agents/{{ lane.id }}.md` (writes only to this folder)
- Files: {{ lane.files_list }}
