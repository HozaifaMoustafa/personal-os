import shutil

import pytest

import _yaml
import setup as setup_mod
import validate_data
from conftest import ROOT

DATA = ("profiles", "tracks", "lane_types", "templates", "schemas")


@pytest.fixture
def tree(tmp_path):
    for item in DATA:
        shutil.copytree(ROOT / item, tmp_path / item)
    return tmp_path


def edit(tree, rel, old, new):
    p = tree / rel
    text = p.read_text(encoding="utf-8")
    assert old in text, (rel, old)
    p.write_text(text.replace(old, new, 1), encoding="utf-8")
    return p


def test_every_shipped_data_file_is_valid():
    results = validate_data.Validator(ROOT).validate_all()
    assert len(results) >= 2 + 6 + 8
    assert {k: v for k, v in results.items() if v} == {}


def test_cli_exit_codes(tree, capsys):
    assert validate_data.main(["--root", str(tree)]) == 0
    assert "data files valid" in capsys.readouterr().out
    edit(tree, "tracks/ai-ml.yaml", "name: AI / Machine Learning\n", "")
    assert validate_data.main(["--root", str(tree)]) == 1
    assert "ERROR tracks/ai-ml.yaml: name: required field is missing" in capsys.readouterr().out


@pytest.mark.parametrize("rel,old,new,message", [
    ("tracks/web-development.yaml", "id: web-development", "id: web-dev",
     "id: 'web-dev' must equal the file name 'web-development'"),
    ("tracks/web-development.yaml", "    stage: 1\n  - name: JavaScript fundamentals",
     "    stage: one\n  - name: JavaScript fundamentals", "topics[0].stage: expected int, got str"),
    ("tracks/web-development.yaml", "  - name: Deployment, CI and monitoring\n    stage: 5",
     "  - name: Deployment, CI and monitoring\n    stage: 1", "topics must be in learning order"),
    ("tracks/web-development.yaml", "  - Did you check accessibility and performance on your latest page?\n",
     "  - Did you check accessibility and performance on your latest page?\n  - q3\n  - q4\n",
     "weekly_questions: allows at most 3 item(s), has 4"),
    ("tracks/web-development.yaml", "name: Web Development\n", "name: Web Development\ncolour: blue\n",
     "colour: unknown field"),
    ("profiles/student.yaml", "lite_lanes: [courses, study, admin]", "lite_lanes: [courses, study, nope]",
     "lite_lanes[2]: 'nope' does not exist in lane_types/"),
    ("profiles/student.yaml", "lite_lanes: [courses, study, admin]", "lite_lanes: [courses]",
     "lite_lanes: needs at least 2 item(s), has 1"),
    ("profiles/graduate.yaml", "lite_lanes: [jobs, portfolio, admin]", "lite_lanes: [jobs, portfolio, courses]",
     "lite_lanes: courses not in lanes"),
    ("lane_types/research.yaml", "  rules: [citation_accuracy]", "  rules: [made_up_rule]",
     "rule 'made_up_rule' has no file templates/rules/made_up_rule.md"),
    ("lane_types/jobs.yaml", "track_fields: [role_keywords, interview_topics, projects]",
     "track_fields: [role_keywords, salaries]", "'salaries' is not a track field"),
    ("lane_types/jobs.yaml", "  - lane/jobs/offers.md", "  - lane/jobs/missing.md",
     "template file templates/lane/jobs/missing.md does not exist"),
    ("lane_types/admin.yaml", "shared: false", "shared: maybe", "shared: expected bool, got str"),
    ("lane_types/admin.yaml", "  tools: [Read, Glob, Grep, Edit, Write]", "  tools: [Read, Bash]",
     "agent.tools[1]: 'Bash' is not one of"),
])
def test_bad_files_fail_with_clear_messages(tree, rel, old, new, message):
    path = edit(tree, rel, old, new)
    errors = validate_data.Validator(tree).validate_file(path)
    assert any(message in e for e in errors), errors
    assert all(e.startswith(rel) for e in errors)


def test_yaml_syntax_error_is_reported_not_raised(tree):
    path = edit(tree, "tracks/ai-ml.yaml", "id: ai-ml", "id: {ai: ml}")
    errors = validate_data.Validator(tree).validate_file(path)
    assert errors and "flow mappings are not supported" in errors[0]


def test_setup_refuses_invalid_data_file(tree, monkeypatch, run_setup, capsys):
    (tree / "TEMPLATE_VERSION").write_text("0.0.0\n", encoding="utf-8")
    edit(tree, "tracks/ai-ml.yaml", "name: AI / Machine Learning\n", "")
    monkeypatch.setattr(setup_mod, "TEMPLATE_ROOT", tree)
    monkeypatch.setattr(setup_mod, "_VALIDATED", {})
    code, ws = run_setup({"tracks": ["ai-ml"]})
    assert code == 2
    assert "tracks/ai-ml.yaml: name: required field is missing" in capsys.readouterr().err
    assert not (ws / "CLAUDE.md").exists()


def test_schema_docs_cover_every_keyword():
    doc = (ROOT / "schemas" / "README.md").read_text(encoding="utf-8")
    used = set()

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key not in ("fields",):
                    used.add(key)
                if key == "fields":
                    for sub in value.values():
                        walk(sub)
                else:
                    walk(value)

    for f in (ROOT / "schemas").glob("*.yaml"):
        walk(_yaml.load_file(f))
    for key in used:
        assert f"`{key}`" in doc, key
