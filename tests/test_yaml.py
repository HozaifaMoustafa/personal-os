from pathlib import Path

import pytest

import _yaml
from conftest import ROOT


def test_round_trip_nested():
    data = {
        "id": "x", "name": "Has: colon", "n": 3, "f": 1.5, "b": True, "none": None,
        "list": ["a", "b c", "#hash"], "empty": [], "map": {}, "deep": [{"k": 1, "l": [1, 2]}, ["x"]],
        "multi": "line one\nline two\n", "arabic": "صندوق الوارد", "datelike": "2026-12-09",
        "numeric_string": "42", "bool_string": "true",
    }
    assert _yaml.loads(_yaml.dumps(data)) == data


def test_comments_block_and_flow():
    src = "a: 1  # c\nb: [x, 'y z', \"w\"]\nc: |\n  l1\n  l2\nd: >-\n  f1\n  f2\nurl: https://x.org/a#b\n"
    assert _yaml.loads(src) == {"a": 1, "b": ["x", "y z", "w"], "c": "l1\nl2\n", "d": "f1 f2",
                                "url": "https://x.org/a#b"}


def test_list_of_maps_and_same_indent_lists():
    src = "items:\n- name: a\n  stage: 1\n- name: b\n  stage: 2\n"
    assert _yaml.loads(src) == {"items": [{"name": "a", "stage": 1}, {"name": "b", "stage": 2}]}


@pytest.mark.parametrize("src", [
    "a:\n\tb: 1\n",          # tab indentation
    "a: {b: 1}\n",           # flow mapping
    "a: &anchor 1\n",        # anchors
    "a: 1\na: 2\n",          # duplicate key
    "a: \"unterminated\n",
    "a: 1\n   b: 2\n",       # bad indentation
])
def test_rejects_unsupported(src):
    with pytest.raises(_yaml.YAMLError):
        _yaml.loads(src)


def test_every_shipped_yaml_file_parses():
    files = [p for p in ROOT.rglob("*.yaml") if ".git" not in p.parts and "demo-workspace" not in p.parts]
    assert files
    for f in files:
        assert isinstance(_yaml.load_file(f), dict), f
