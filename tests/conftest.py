import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import setup as setup_mod  # noqa: E402

TODAY = "2026-12-09"


@pytest.fixture
def run_setup(tmp_path):
    """Run setup.main with an answers dict into tmp_path/ws. Returns (exit_code, ws, stdout)."""

    def _run(answers=None, *extra, target=None, capsys=None):
        ws = target or (tmp_path / "ws")
        args = ["--target", str(ws), "--today", TODAY, *extra]
        if answers is not None:
            f = tmp_path / f"answers_{len(list(tmp_path.glob('answers_*')))}.json"
            f.write_text(json.dumps(answers), encoding="utf-8")
            args += ["--answers", str(f)]
        code = setup_mod.main(args)
        return code, ws

    return _run


def snapshot(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(folder.rglob("*")) if p.is_file()}
