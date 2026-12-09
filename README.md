# personal-os

A template repository that helps students and graduates organize their studies, career, and personal life in one place.

> The full README (quickstart, layers, FAQ) arrives in Phase 6.

## Known limits

- **Date phrases are English-only.** `tools/capture.py` reads "due Friday", "next Thursday", "by 20 December" and "in 2 weeks". Text in Arabic or other languages is captured exactly as written, but its deadline needs `--deadline YYYY-MM-DD` (or HQ sets it during `/triage`).
- **"next <weekday>"** means that weekday in the following week, where weeks begin on the `week_start` you chose in setup. When this differs from "this <weekday>", capture prints both dates so you can correct it.
