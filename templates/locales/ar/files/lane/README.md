> **{{ t.brief_what }}:** {{ t.briefs.lane_README.what }}
> **{{ t.brief_need }}:** {{ t.briefs.lane_README.need }}
> **{{ t.brief_when }}:** {{ t.briefs.lane_README.when }}

# {{ lane.name }}

{{ lane.purpose }}{{ lane.view_note }}

- الوارد (يكتبه المقر HQ): `inboxes/{{ lane.id }}/inbox.md`
- الوكيل: `.claude/agents/{{ lane.id }}.md` (يكتب في هذا المجلد فقط)
- الملفات: {{ lane.files_list }}
