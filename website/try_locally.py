#!/usr/bin/env python3
"""Try the site on this computer, with no accounts and made-up people.

    python website/try_locally.py            # open http://localhost:8800

A small stand-in plays Google's part, so the real sign-in code runs. Notes are kept in memory and
are gone when you stop it with Ctrl+C. Never put this file on the internet: anyone could sign in.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import secrets
import sys
import threading
import time
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, urlencode
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

sys.path.insert(0, str(Path(__file__).resolve().parent))
from web_app import Site  # noqa: E402
from web_login import GoogleLogin  # noqa: E402
from web_store import MemoryStore  # noqa: E402

PEOPLE = {"alex": "alex@example.com", "sara": "sara@example.com", "omar": "omar@example.com"}
INVITED = ("alex@example.com", "sara@example.com")  # omar shows what an uninvited person sees


class StandIn:
    """Plays Google: a page to pick an account, and the token endpoint, with the same checks on the code."""

    def __init__(self, change=None):
        self.codes: dict[str, tuple] = {}
        self.change = change or (lambda claims: claims)  # tests use it to send bad answers

    def __call__(self, environ, start_response):
        if environ["PATH_INFO"] == "/token":
            q = parse_qs(environ["wsgi.input"].read(int(environ["CONTENT_LENGTH"])).decode())
            who, nonce, challenge = self.codes.pop(q["code"][0], (None, None, None))
            proof = base64.urlsafe_b64encode(hashlib.sha256(q["code_verifier"][0].encode()).digest()).rstrip(b"=").decode()
            if not who or proof != challenge or q["client_secret"] != ["trial-secret"]:
                start_response("400 Bad Request", [])
                return [b"{}"]
            claims = self.change({"iss": "stand-in", "aud": q["client_id"][0], "sub": f"id-{who}", "email": PEOPLE[who],
                                  "email_verified": True, "nonce": nonce, "exp": time.time() + 600})
            token = "x." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + ".x"
            start_response("200 OK", [("Content-Type", "application/json")])
            return [json.dumps({"id_token": token}).encode()]
        q = {k: v[0] for k, v in parse_qs(environ["QUERY_STRING"]).items()}
        links = ""
        for who, email in PEOPLE.items():
            code = secrets.token_urlsafe(12)
            self.codes[code] = (who, q["nonce"], q["code_challenge"])
            back = q["redirect_uri"] + "?" + urlencode({"code": code, "state": q["state"]})
            links += f'<p><a id="{who}" href="{back.replace("&", "&amp;")}">{email}</a></p>'
        start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
        return [f"<!doctype html><title>Stand-in</title><h1>Pretend Google</h1><p>Pick a made-up person:</p>{links}".encode()]


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class Server(ThreadingMixIn, WSGIServer):
    daemon_threads = True


def serve(app, port: int = 0):
    server = make_server("127.0.0.1", port, app, server_class=Server, handler_class=Quiet)
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    return server


def start(port: int = 0, store=None, change=None):
    """The site and the stand-in, both on this computer. Returns (address, site, function that stops both)."""
    google = serve(StandIn(change))
    base = f"http://localhost:{google.server_port}"
    holder: dict = {}
    server = serve(lambda e, s: holder["site"](e, s), port)
    origin = f"http://localhost:{server.server_port}"
    login = GoogleLogin("trial", "trial-secret", origin + "/login/callback", base + "/pick", f"http://127.0.0.1:{google.server_port}/token", ("stand-in",))
    holder["site"] = Site(store or MemoryStore(), login, origin, INVITED)

    def stop():
        for s in (server, google):
            s.shutdown()
            s.server_close()
    return origin, holder["site"], stop


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8800)
    address, _, stop_all = start(ap.parse_args().port)
    print(f"Open {address}  (made-up people, notes are forgotten when you stop it)\nPress Ctrl+C to stop.", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        stop_all()
