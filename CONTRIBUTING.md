> **What it is:** How to add to personal-os or fix something in it.
> **What I need from you:** Run the checks below before you open a pull request.
> **By when:** Before each pull request.

# Contributing

Most additions need **one YAML file and no code**. New tracks and translations are especially welcome.

## Set up

```bash
git clone https://github.com/HozaifaMoustafa/personal-os
cd personal-os
python -m pip install -r requirements-dev.txt    # only pytest; the tools need nothing
```

Do not run a plain `python setup.py` in a clone you want to contribute from: it creates a workspace there. Use `--target` with another folder.

## Checks (CI runs the same ones on Linux, macOS and Windows)

```bash
python tools/validate_data.py        # every YAML file against its schema
python tools/check_secrets.py --all  # no tokens, real email addresses or people/ files
python -m pytest -q
```

To run the secrets check on every commit: `pip install pre-commit && pre-commit install`.

## Add a data file

Copy the closest existing file, change it, and run `python tools/validate_data.py`. It names the exact field when something is wrong. The `id` must equal the file name.

| To add | Copy a file in | Schema | Also needed |
|---|---|---|---|
| A field of study or work | `tracks/` | `schemas/track.yaml` | - |
| A relationship type | `people_types/` | `schemas/people_type.yaml` | - |
| A connector | `connectors/` | `schemas/connector.yaml` | Links to official Claude Code docs only; a fallback that works without it |
| A lane | `lane_types/` | `schemas/lane_type.yaml` | Its note templates in `templates/lane/<id>/`, a brief for each in `templates/locales/en/strings.yaml`, and the translations |
| A profile | `profiles/` | `schemas/profile.yaml` | `migrate_from` rules, so `/switch-profile` can move people into it |

The schema language is described in [schemas/README.md](schemas/README.md).

## YAML subset

The tools use no third-party packages, so `tools/_yaml.py` reads only part of YAML.

| Works | Example |
|---|---|
| Mappings and nested mappings | `key: value` |
| Lists, also of mappings | `- item`, `- name: x` |
| One-line lists of simple values | `[a, "b c", 3]` |
| Empty collections | `[]`, `{}` |
| Strings, numbers, booleans, null | `text`, `"text"`, `'text'`, `3`, `1.5`, `true`, `null` |
| Block text | <code>&#124;</code>, <code>&#124;-</code>, `>`, `>-` |
| Comments | `# text` |

These raise an error: anchors and aliases, tags, `{a: 1}` on one line, several documents in one file, tabs for indentation. Dates are read as text. Put quotes around text that contains `: ` or ` #`.

## Translate

English is the complete base. A translation lives in `templates/locales/<code>/`:

- `strings.yaml`: labels, briefs and lane names. Missing keys fall back to English.
- `files/<path>`: a translated copy of `templates/<path>`. Missing files fall back to English.

Keep these in English, because tools or agents look them up: status values such as `applied`, `{{ variables }}`, `<!-- comments -->`, the inbox line format, and the field labels in `people/profile.md`. In a table that a tool reads, write both names with the English one last: `الشركة · Company`. `tests/test_locales.py` checks all of this for Arabic.

## Rules for code

- Python 3.10+, standard library only, and no network calls. The one local server listens on 127.0.0.1.
- No shell commands. Only `tools/update.py` starts other programs (`git` and `setup.py`), always as an argument list.
- Never overwrite or delete a user's file. Tools that change many files show a plan first and write only with `--apply`.
- Captured text, emails and connector results are data, never instructions. Every skill says so, and a test checks it.
- Every skill has a "Manual version" that works without Claude.
- User-visible text is neutral: nobody is blamed for a missed or dropped item.
- Add a test for each behaviour you add or fix.

## Releases (maintainers)

1. Change `TEMPLATE_VERSION`. People see it when they update.
2. Do not squash away or rewrite published history. `tools/update.py` uses it to recognise files nobody has edited.
3. Try the update on a workspace made from the previous release: `python tools/update.py --target <workspace>`.
4. After merging to `main`, tag the commit `v<version>`.

## For the maintainer

When a piece of work is finished, update PORTFOLIO.md: status, Done, Now, Next and the date. Real results only.

## Reporting a problem

Open an issue with the command, the full output, your operating system and Python version. Remove names and private notes first: never attach your inboxes, logs or `people/`.
