"""The real site. Everything private comes from environment variables, never from this folder.

SITE_ORIGIN, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, MONGODB_URI, INVITED_EMAILS (comma separated).
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from web_app import Site  # noqa: E402
from web_login import GoogleLogin  # noqa: E402
from web_store import MongoStore  # noqa: E402


def build(env=os.environ) -> Site:
    names = ("SITE_ORIGIN", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "MONGODB_URI", "INVITED_EMAILS")
    missing = [n for n in names if not env.get(n)]
    if missing:
        raise RuntimeError("missing settings: " + ", ".join(missing))
    origin = env["SITE_ORIGIN"].rstrip("/")
    if not origin.startswith("https://"):
        raise RuntimeError("SITE_ORIGIN must start with https://")
    login = GoogleLogin(env["GOOGLE_CLIENT_ID"], env["GOOGLE_CLIENT_SECRET"], origin + "/login/callback")
    return Site(MongoStore(env["MONGODB_URI"]), login, origin, env["INVITED_EMAILS"].split(","))


if __name__ != "__main__":
    app = build()
