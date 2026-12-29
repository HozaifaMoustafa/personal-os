"""One person's workspace: built by setup.py, opened in a private temporary folder for each request.

The rules are the ones in tools/ (capture, triage, cap, radar). Nothing here decides anything.
"""
from __future__ import annotations

import datetime as dt
import io
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
for folder in (ROOT, ROOT / "tools"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
import _yaml  # noqa: E402
import setup as setup_mod  # noqa: E402
import ui_server  # noqa: E402

MAX_BYTES = 2_000_000  # a new workspace is about 50 KB
TRIES = 6
NOT_KEPT = (".personal-os", ".claude/settings.local.json")  # belong to one computer


# what the page asks before a yes; the same for everyone, so never stored with a person's notes
QUESTIONS = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
             for kind in ("profiles", "tracks") for p in (ROOT / kind).glob("*.yaml")}


class Full(ui_server.ApiError):
    def __init__(self):
        super().__init__(413, "full", "this workspace is full")


def _kept(rel: str) -> bool:
    return not any(rel == item or rel.startswith(item + "/") for item in (*setup_mod.RUNTIME_ITEMS, *NOT_KEPT))


def read(folder: Path) -> dict:
    names = ((p, p.relative_to(folder).as_posix()) for p in folder.rglob("*") if p.is_file())
    return {rel: p.read_bytes().decode("utf-8") for p, rel in names if _kept(rel)}


def write(folder: Path, files: dict) -> None:
    for rel, text in files.items():
        parts = PurePosixPath(rel).parts
        if not parts or rel.startswith("/") or ".." in parts or "\\" in rel or ":" in rel:
            raise ValueError("bad path in a stored workspace")
        target = folder.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))


def new_demo(lang: str, today: dt.date) -> dict:
    """Made-up notes, to look around without using real ones."""
    demo = ROOT / "examples" / "demo"
    raw = {**setup_mod.load_answers_file(demo / "answers.yaml"), "demo": True, "note_language": lang}
    return new_own(raw, today, _yaml.load_file(demo / "seed.yaml"))


def new_own(raw: dict, today: dt.date, seed: dict | None = None) -> dict:
    """A new workspace from a person's answers, exactly as setup.py makes it."""
    answers, _ = setup_mod.normalize(raw)
    with tempfile.TemporaryDirectory(prefix="pos-") as tmp:
        folder = Path(tmp).resolve() / "ws"
        setup_mod.generate(answers, folder, today=today, demo_seed=seed)
        return read(folder)


def is_demo(files: dict) -> bool:
    return bool(_yaml.loads(files["personal-os.yaml"]).get("demo"))


def as_zip(files: dict) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, text in sorted(files.items()):
            z.writestr("personal-os/" + rel, text.encode("utf-8"))
    return out.getvalue()


def run(store, person: str, today: dt.date, action):
    """Open the workspace, let `action(app)` use the normal app on it, and keep what it changed.

    If the same person saved from another device in between, the action runs again on the newer notes.
    """
    for _ in range(TRIES):
        found = store.load(person)
        if found is None:
            raise ui_server.ApiError(401, "signed_out", "sign in first")
        version, files = found
        with tempfile.TemporaryDirectory(prefix="pos-") as tmp:
            folder = Path(tmp).resolve()
            write(folder, files)
            write(folder, QUESTIONS)
            result = action(ui_server.App(folder, "", today.isoformat()))
            after = read(folder)
        if after == files:
            return result
        if sum(len(t.encode("utf-8")) for t in after.values()) > MAX_BYTES:
            raise Full()
        if store.save(person, version, after):
            return result
    raise ui_server.ApiError(503, "busy", "saved from another device at the same time; try again")
