> **{{ t.brief_what }}:** {{ t.briefs.root_Decision_Log.what }}
> **{{ t.brief_need }}:** {{ t.briefs.root_Decision_Log.need }}
> **{{ t.brief_when }}:** {{ t.briefs.root_Decision_Log.when }}

# Decision Log

Format: `## D-NNN · YYYY-MM-DD · <title>` followed by Decision / Why / Alternatives / Owner. Never edit old entries. Supersede them with a new one.

## D-001 · {{ today }} · Workspace created
- **Decision:** Set up personal-os in {{ mode_label }} mode with the {{ profile.name }} profile ({{ tracks_label }}). Lanes: {{ lane_ids }}.
- **Why:** {{ user.main_goal }}
- **Alternatives:** {{ alternatives }}
- **Owner:** {{ user.name }}
