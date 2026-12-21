"""Login providers of the server (docs/specs/07-hosted.md, "Open server"; spec 09 plugs
SSO in here; decision fc728349: SSO is proprietary, passkeys stay the only way to
sign person events in every edition).

A provider opens login sessions: it installs its routes on the app and, once it
knows who signed in, mints an account session in the shared `AccountSessions` for a person
of one log, which the node's read and draft routes then act for. A provider
never signs an event; a signature still takes that person's passkey.

The open server ships `passkey`, whose routes are the node's
(`agatha_node.login`, `/api/t/{team}/login`), and `password`
(`agatha_node.passwords`). `GET /api/login/providers` lists the installed ones
for the web app.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from agatha_node import passwords
from agatha_node.access import AccountSessions
from agatha_node.config import Home
from fastapi import FastAPI


@dataclass(frozen=True)
class LoginContext:
    """What a provider gets: the node home and the login sessions it may open."""

    home: Home
    logins: AccountSessions


class LoginProvider(Protocol):
    name: str

    def install(self, app: FastAPI, context: LoginContext) -> None:
        """Add the provider's routes; called once, before the web app's catch-all."""

    def describe(self) -> dict[str, Any]:
        """What the web app needs to offer this provider (a label, its start route)."""


class PasskeyProvider:
    """Passkey sign-in: the node's own routes, installed by `create_app`."""

    name = "passkey"

    def install(self, app: FastAPI, context: LoginContext) -> None:
        return None  # agatha_node.login.add_routes, already on the node app

    def describe(self) -> dict[str, Any]:
        return {"name": self.name, "options": "/api/login/options"}


class PasswordProvider:
    """A username and password a passkey session set: reads and drafts, never signs."""

    name = "password"

    def install(self, app: FastAPI, context: LoginContext) -> None:
        passwords.add_routes(app, context.home, context.logins)

    def describe(self) -> dict[str, Any]:
        return {"name": self.name, "login": "/api/login/password"}


def install(app: FastAPI, context: LoginContext, providers: Sequence[LoginProvider]) -> None:
    for provider in providers:
        provider.install(app, context)

    def listed() -> dict[str, Any]:
        return {"providers": [p.describe() for p in providers]}

    app.add_api_route("/api/login/providers", listed, methods=["GET"])
