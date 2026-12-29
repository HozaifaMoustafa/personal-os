"""Where the hosted site keeps things: one document per person, and sign-in sessions.

A workspace is the same set of text files setup.py writes, kept as [{"path", "text"}, ...] with a
version number. A change is saved only if nobody saved in between (`save` returns False otherwise).
Both stores behave the same: MemoryStore for the local trial, MongoStore for the real site.
"""
from __future__ import annotations

import datetime as dt
import threading


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class MemoryStore:
    """Forgets everything when the program stops."""

    def __init__(self):
        self._lock = threading.Lock()
        self._spaces: dict[str, tuple[int, dict]] = {}
        self._sessions: dict[str, dict] = {}

    def load(self, person: str) -> tuple[int, dict] | None:
        with self._lock:
            found = self._spaces.get(person)
            return (found[0], dict(found[1])) if found else None

    def create(self, person: str, files: dict) -> None:
        with self._lock:
            self._spaces.setdefault(person, (1, dict(files)))

    def save(self, person: str, version: int, files: dict) -> bool:
        with self._lock:
            if self._spaces.get(person, (None,))[0] != version:
                return False
            self._spaces[person] = (version + 1, dict(files))
            return True

    def delete(self, person: str) -> None:
        """The notes and every session of this person, on all devices."""
        with self._lock:
            self._spaces.pop(person, None)
            self._sessions = {k: s for k, s in self._sessions.items() if s["person"] != person}

    def add_session(self, key: str, person: str, email: str, until: dt.datetime) -> None:
        with self._lock:
            self._sessions[key] = {"person": person, "email": email, "until": until}

    def session(self, key: str) -> dict | None:
        with self._lock:
            found = self._sessions.get(key)
            return dict(found) if found and found["until"] > now() else None

    def end_session(self, key: str) -> None:
        with self._lock:
            self._sessions.pop(key, None)


class MongoStore:
    def __init__(self, uri: str, database: str = "personal_os"):
        from pymongo import MongoClient  # only the real site needs it: pyproject.toml

        db = MongoClient(uri, tz_aware=True, serverSelectionTimeoutMS=8000, maxPoolSize=10)[database]
        self._spaces, self._sessions = db["workspaces"], db["sessions"]
        self._sessions.create_index("until", expireAfterSeconds=0)  # MongoDB removes ended sessions

    @staticmethod
    def _pack(files: dict) -> list:  # a list, because paths hold dots and MongoDB reads dots in names
        return [{"path": p, "text": t} for p, t in sorted(files.items())]

    def load(self, person: str) -> tuple[int, dict] | None:
        found = self._spaces.find_one({"_id": person})
        return (found["version"], {f["path"]: f["text"] for f in found["files"]}) if found else None

    def create(self, person: str, files: dict) -> None:
        from pymongo.errors import DuplicateKeyError

        try:
            self._spaces.insert_one({"_id": person, "version": 1, "created": now(), "files": self._pack(files)})
        except DuplicateKeyError:
            pass  # signed in twice at the same moment: the first one counts

    def save(self, person: str, version: int, files: dict) -> bool:
        done = self._spaces.update_one({"_id": person, "version": version},
                                       {"$set": {"files": self._pack(files), "saved": now()}, "$inc": {"version": 1}})
        return done.matched_count == 1

    def delete(self, person: str) -> None:
        self._sessions.delete_many({"person": person})  # first, so no device can write in between
        self._spaces.delete_one({"_id": person})

    def add_session(self, key: str, person: str, email: str, until: dt.datetime) -> None:
        self._sessions.insert_one({"_id": key, "person": person, "email": email, "until": until})

    def session(self, key: str) -> dict | None:
        return self._sessions.find_one({"_id": key, "until": {"$gt": now()}})

    def end_session(self, key: str) -> None:
        self._sessions.delete_one({"_id": key})
