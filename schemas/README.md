> **What it is:** Schemas for every data file (profiles, tracks, lane types; connectors and people types follow in later phases).
> **What I need from you:** Run `python tools/validate_data.py` after adding or editing a data file.
> **By when:** Before every commit that touches data files (CI runs it too).

# Mini-schema language

Each `schemas/<kind>.yaml` describes `<kind>s/*.yaml` (for example `schemas/track.yaml` → `tracks/*.yaml`).
A schema node is a mapping with these keys:

| Key | Meaning |
|---|---|
| `type` | `str`, `slug` (lowercase letters, digits, `-`), `int`, `bool`, `list`, `map`, `any` |
| `required` | `true` if the key must be present (map fields only) |
| `description` | Free text for humans |
| `enum` | List of allowed values |
| `min` / `max` | Bounds for `int` |
| `min_items` / `max_items` | Bounds for `list` |
| `unique` | `true`: list items must not repeat |
| `items` | Schema node for each list item |
| `fields` | For `map`: schema node per known key. Unknown keys are errors unless `allow_extra: true` |
| `allow_extra` | For `map` with `fields`: `true` allows keys that are not listed |
| `values` | For `map` with free-form keys: schema node for every value |
| `keys_ref` / `ref` | Keys or value must be an existing id in that folder, e.g. `lane_types` |
| `template_ref` | Value is a path under `templates/` that must exist |
| `rule_ref` | Value is a rule id; `templates/rules/<id>.md` must exist |
| `field_of` | Value must be a field name defined in another schema, e.g. `track` |

Cross-file checks done in code (`tools/validate_data.py`): the `id` equals the file name; a profile's
`lite_lanes` are part of its `lanes`; `shared_lane_views` keys are shared lanes; track topic stages never go down (learning order).

The YAML subset these files may use is documented in CONTRIBUTING.md ("YAML subset").
