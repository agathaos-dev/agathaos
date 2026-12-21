"""Username and password sign-in on a hosted node (decision a61640f5, record 0203).

A person signed in with a passkey sets a password bound to that passkey. The
password opens an account session that reads and drafts and never signs.
"""

from __future__ import annotations

import functools
import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict
from dataclasses import asdict
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

from agatha_node.access import AccountSessions, Login, _logins_of
from agatha_node.config import Home
from agatha_node.login import COOKIE, set_cookie

SCRYPT_N = 2**15
MIN_PASSWORD, MAX_PASSWORD = 12, 1024
USERNAME = re.compile(r"[a-z0-9][a-z0-9._@+-]{2,63}")
MAX_FAILURES, FAILURE_WINDOW_S = 5, 15 * 60


class Credentials(BaseModel):
    username: str
    password: str

    @property
    def user(self) -> str:
        return self.username.strip().lower()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${SCRYPT_N}${salt.hex()}${_scrypt(password, salt, SCRYPT_N).hex()}"


def check_password(password: str, stored: str) -> bool:
    _, n, salt, digest = stored.split("$")
    return hmac.compare_digest(
        _scrypt(password, bytes.fromhex(salt), int(n)), bytes.fromhex(digest)
    )


def _scrypt(password: str, salt: bytes, n: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=8, p=1, maxmem=2**26, dklen=32)


@functools.cache
def _decoy() -> str:
    """Checked for an unknown username, so it takes as long as a wrong password."""
    return hash_password(secrets.token_hex())


def add_routes(app: FastAPI, home: Home, logins: AccountSessions) -> None:
    failures: defaultdict[str, list[float]] = defaultdict(list)

    def passkey_login(request: Request) -> Login:
        found = logins.of_request(request, request.cookies.get(COOKIE))
        if not found:
            raise HTTPException(401, "sign in with your passkey")
        passkey = next((x for x in found if x.key and not x.password), None)
        if passkey is None:
            raise HTTPException(403, "set a password from a session opened with your passkey")
        return passkey

    def save(person: str, row: tuple[str, ...] | None) -> None:
        """Replace the person's password and end the sessions the old one opened."""
        with logins.database() as db:
            db.execute("DELETE FROM account_passwords WHERE person = ?", (person,))
            if row is not None:
                db.execute("INSERT INTO account_passwords VALUES (?, ?, ?, ?)", row)
            for session, text in db.query(
                "SELECT id, logins FROM account_sessions WHERE kind = 'login'"
            ):
                if any(x.password and x.person == person for x in _logins_of(str(text))):
                    db.execute("DELETE FROM account_sessions WHERE id = ?", (session,))

    @app.get("/api/account/password")
    def password_state(request: Request) -> dict[str, Any]:
        found = logins.of_request(request, request.cookies.get(COOKIE))
        if not found:
            raise HTTPException(401, "sign in with your passkey")
        with logins.database() as db:
            rows = db.query(
                "SELECT username FROM account_passwords WHERE person = ?", (found[0].person,)
            )
        can_set = any(x.key and not x.password for x in found)
        return {"username": str(rows[0][0]) if rows else None, "can_set": can_set}

    @app.put("/api/account/password")
    def set_password(body: Credentials, request: Request) -> dict[str, Any]:
        owner = passkey_login(request)
        if not USERNAME.fullmatch(body.user):
            raise HTTPException(422, "a username has 3 to 64 of a-z 0-9 . _ @ + -")
        if not MIN_PASSWORD <= len(body.password) <= MAX_PASSWORD:
            raise HTTPException(422, f"a password has {MIN_PASSWORD} characters or more")
        with logins.database() as db:
            taken = db.query(
                "SELECT person FROM account_passwords WHERE username = ?", (body.user,)
            )
        if taken and taken[0][0] != owner.person:
            raise HTTPException(409, f"the username {body.user} is taken")
        save(owner.person, (owner.person, body.user, owner.key, hash_password(body.password)))
        return {"username": body.user}

    @app.delete("/api/account/password")
    def remove_password(request: Request) -> dict[str, Any]:
        save(passkey_login(request).person, None)
        return {"username": None}

    @app.post("/api/login/password")
    def password_login(body: Credentials, request: Request, response: Response) -> dict[str, Any]:
        config = home.load()
        if config.hosted is None:
            raise HTTPException(404, "this node is not hosted")
        now = time.monotonic()
        recent = failures[body.user] = [
            t for t in failures[body.user] if t > now - FAILURE_WINDOW_S
        ]
        if len(recent) >= MAX_FAILURES:
            raise HTTPException(
                429, "too many failed sign-ins: wait 15 minutes or use your passkey"
            )
        with logins.database() as db:
            rows = db.query(
                "SELECT person, key, hash FROM account_passwords WHERE username = ?", (body.user,)
            )
        person, key, stored = (str(x) for x in rows[0]) if rows else ("", "", _decoy())
        good = len(body.password) <= MAX_PASSWORD and check_password(body.password, stored)
        opened = [Login(team, person, key, password=True) for team in sorted(config.teams)]
        found = [x for x in opened if rows and good and (logins.check is None or logins.check(x))]
        if not found:
            recent.append(now)
            raise HTTPException(401, "sign-in refused: wrong username or password")
        failures.pop(body.user, None)
        token = logins.mint(*found, device=request.headers.get("user-agent", ""))
        set_cookie(response, token, logins.ttl_s, config.hosted)
        return {"logins": [asdict(x) for x in found]}
