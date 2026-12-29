"""Sign in with Google (OpenID Connect, authorization code with PKCE). No passwords are kept here.

It asks Google for the account id and email address only. The ID token is read straight from
Google's token endpoint over TLS, so its signature needs no second check
(OpenID Connect Core 1.0, section 3.1.3.7, point 6); issuer, audience, expiry and nonce are checked.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode

AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
EXCHANGE = "https://oauth2.googleapis.com/token"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")


class LoginError(Exception):
    """Sign-in did not complete. The message is for the log, not for the page."""


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


class GoogleLogin:
    def __init__(self, client_id: str, client_secret: str, redirect_uri: str,
                 authorize: str = AUTHORIZE, exchange: str = EXCHANGE, issuers: tuple = ISSUERS):
        self.client_id, self.client_secret, self.redirect_uri = client_id, client_secret, redirect_uri
        self.authorize, self.exchange, self.issuers = authorize, exchange, issuers

    def start(self) -> tuple[str, str]:
        """(where to send the browser, what to keep in its short-lived cookie)"""
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        url = self.authorize + "?" + urlencode({
            "client_id": self.client_id, "redirect_uri": self.redirect_uri, "response_type": "code",
            "scope": "openid email", "state": state, "nonce": nonce, "prompt": "select_account",
            "code_challenge": _b64(hashlib.sha256(verifier.encode("ascii")).digest()), "code_challenge_method": "S256"})
        return url, f"{state}.{nonce}.{verifier}"

    def finish(self, query: dict, kept: str) -> tuple[str, str]:
        """(Google's stable account id, email) of the person who just signed in."""
        parts = kept.split(".")
        given = (query.get("state") or [""])[0]
        if len(parts) != 3 or not hmac.compare_digest(given.encode("utf-8"), parts[0].encode("utf-8")):
            raise LoginError("state does not match")
        code = (query.get("code") or [""])[0]
        if not code:
            raise LoginError("no code: " + (query.get("error") or ["unknown"])[0][:40])
        body = urlencode({"code": code, "client_id": self.client_id, "client_secret": self.client_secret,
                          "redirect_uri": self.redirect_uri, "grant_type": "authorization_code",
                          "code_verifier": parts[2]}).encode("ascii")
        try:
            with urllib.request.urlopen(urllib.request.Request(self.exchange, data=body), timeout=10) as answer:
                raw = json.loads(answer.read(200_000))["id_token"].split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
        except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError, AttributeError, TypeError) as exc:
            raise LoginError(f"token request failed: {type(exc).__name__}") from None
        return self._check(claims, parts[1])

    def _check(self, claims: dict, nonce: str) -> tuple[str, str]:
        if not isinstance(claims, dict) or claims.get("iss") not in self.issuers:
            raise LoginError("wrong issuer")
        if claims.get("aud") != self.client_id:
            raise LoginError("token is for another app")
        if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < time.time():
            raise LoginError("token expired")
        if not hmac.compare_digest(str(claims.get("nonce", "")).encode("utf-8"), nonce.encode("utf-8")):
            raise LoginError("nonce does not match")
        if claims.get("email_verified") is not True or not claims.get("email") or not claims.get("sub"):
            raise LoginError("no verified email")
        return str(claims["sub"]), str(claims["email"]).lower()
