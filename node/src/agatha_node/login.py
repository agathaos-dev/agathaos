"""Passkey login on a hosted node (docs/decisions/0139).

A hosted node (config `[hosted] origin`) serves every person of its teams at one
origin, such as `https://app.example.com`. A person signs in with a WebAuthn
authentication ceremony instead of a one-use code from the CLI:

    POST /api/t/{team}/login/options   {} -> assertion options: a random challenge,
                                       no allowCredentials (the browser offers its
                                       discoverable passkeys for the team's latest
                                       RP ID at a related origin, else for the
                                       origin's host; decision fe6874c9)
    POST /api/t/{team}/login           {credential_id, client, authenticator,
                                       signature} -> {team, person, key}, and the
                                       login cookie
    POST /api/login/options            {} -> the same options for no team in particular,
                                       with an RP ID only when every team has it
    POST /api/login                    the assertion -> {logins: [{team, person, key}]},
                                       and one login cookie for every hosted team
                                       where that passkey is an active key of a
                                       person with a role (decision 438e6989)
    POST /api/logout                   ends the login session
    GET  /api/account/sessions         the signed-in devices of the persons this
                                       session is signed in as (Settings; on a local
                                       node, the node's person's local sessions)
    DELETE /api/account/sessions/{id}  ends one of them

The assertion is checked against every registered, unrevoked presence key of
the team, as the log holds it; the key that verifies names the person, who must
hold a role in the team (403 otherwise: a person whose roles were all revoked
reads nothing). A login
signs no event and nothing reaches the log: it only opens an account session
(`agatha_node.access.AccountSessions`), persisted by the node as a digest, which
lasts 30 days from its last use and survives a restart (decision 5f7c3535). The
credential map learns the credential at the first login (decision 0130 learns it
at the first signature), so the person's later signatures list it.

The cookie is HttpOnly, SameSite=Strict, Path=/, and Secure on an https origin.
Writes that carry it must come from the hosted origin (`api.py` checks the
Origin header).
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from agatha_core.encoding import b64url_decode, b64url_encode
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

from agatha_node import replicas, webauthn
from agatha_node.access import AccountSessions, Login
from agatha_node.config import Config, Credential, Home
from agatha_node.team import TeamNode, fresh_state, of_head, team_header
from agatha_node.team import team_doc as shared_team_doc

COOKIE = "agatha_login"
CEREMONY_TTL_S = 300.0
MAX_CREDENTIAL_ID = 1023  # bytes (WebAuthn L3, section 4, "Credential ID")


class LoginIn(BaseModel):
    credential_id: str
    client: str
    authenticator: str
    signature: str


def registered_public_key(node: TeamNode, entry: dict[str, Any]) -> str | None:
    """The public key of a key in the projection's `keys`, read from the event that
    registered it (`team.created` carries the founder's as `initial_key`)."""
    stored = node.store.get(entry["registered_by"])
    if stored is None or stored.event is None:
        return None
    data = stored.event["data"]
    genesis = stored.event["type"] in ("team.created", "organization.created")
    registered = data["initial_key"] if genesis else data
    return str(registered["public_key"])


def presence_keys(node: TeamNode, doc: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Key id -> (person, public key) of the team's registered, unrevoked presence keys;
    a key revoked in the project's organization log is left out before its replica
    lands (`agatha_node.replicas`). Kept per log state and revoked set
    (docs/decisions/0184): a request reads no registering event again."""
    revoked = frozenset(replicas.revoked_in_organization(node, doc))

    def compute() -> dict[str, tuple[str, str]]:
        found = {}
        for key, entry in sorted(doc.get("keys", {}).items()):
            if entry.get("key_class") != "presence" or "revoked_by" in entry or key in revoked:
                continue
            public_key = registered_public_key(node, entry)
            if public_key is not None:
                found[key] = (str(entry["person"]), public_key)
        return found

    return dict(of_head(node, doc, "presence_keys", revoked, compute))


def add_routes(
    app: FastAPI,
    home: Home,
    config: Callable[[], Config],
    open_team: Callable[[str], AbstractContextManager[TeamNode]],
    logins: AccountSessions,
) -> None:
    # challenge (base64url) -> (team, or None for any team, expiry)
    ceremonies: dict[str, tuple[str | None, float]] = {}
    lock = threading.Lock()

    def origin_for(doc: dict[str, Any], team: str) -> str:
        """The hosted origin, which must be one of the team's WebAuthn origins."""
        origin = config().hosted
        if origin is None:
            raise HTTPException(404, "this node is not hosted: open the link the agatha CLI prints")
        log = doc.get("team") or doc.get("organization")  # a project or organization log
        if log is None or origin not in log["webauthn_origins"]:
            raise HTTPException(
                409, f"{origin} is not a WebAuthn origin of {team}: an admin adds it first"
            )
        return origin

    def rp_ids_of(doc: dict[str, Any]) -> list[str]:
        """The log's RP IDs, in the order added (`team.rp_id_added`)."""
        log = doc.get("team") or doc.get("organization") or {}
        return [str(r) for r in log.get("webauthn_rp_ids", [])]

    def shared_rp_ids() -> list[str]:
        """The RP IDs every team on this node has: the one-button sign-in verifies the
        assertion in each team, so its RP ID must be one of each's."""
        shared: list[str] | None = None
        for team in sorted(config().teams):
            header = team_header(home, config(), team)
            rp_ids = [str(r) for r in header.get("webauthn_rp_ids", [])]
            shared = rp_ids if shared is None else [r for r in shared if r in rp_ids]
        return shared or []

    def team_doc(team: str) -> dict[str, Any]:
        found = shared_team_doc(home, config(), team)
        if found is None:
            raise HTTPException(404, f"team {team} is not on this node")
        return found

    def new_ceremony(team: str | None) -> bytes:
        challenge = secrets.token_bytes(32)
        with lock:
            now = time.monotonic()
            for named in [c for c, (_, expires) in ceremonies.items() if expires <= now]:
                del ceremonies[named]
            ceremonies[b64url_encode(challenge)] = (team, now + CEREMONY_TTL_S)
        return challenge

    def take_ceremony(body: LoginIn, team: str | None) -> bytes:
        """The challenge of the ceremony the assertion answers, used up."""
        try:
            named = webauthn.login_challenge(body.client)
            size = len(b64url_decode(body.credential_id))
        except (webauthn.LoginError, ValueError) as exc:
            raise HTTPException(422, f"sign-in refused: {exc}") from exc
        if not 0 < size <= MAX_CREDENTIAL_ID:
            raise HTTPException(422, "sign-in refused: the credential id is malformed")
        with lock:
            ceremony = ceremonies.pop(named, None)
        if ceremony is None or ceremony[0] != team or ceremony[1] < time.monotonic():
            raise HTTPException(409, "the sign-in expired: start it again")
        return b64url_decode(named)

    def verified(team: str, challenge: bytes, body: LoginIn) -> tuple[Login, str, str]:
        """The login the assertion opens in `team`, the origin and the key's public key.
        401 when no active presence key of the team verifies it, 403 when its person
        holds no role there."""
        if team not in config().teams:
            raise HTTPException(404, f"team {team} is not on this node")
        with open_team(team) as node:
            doc = fresh_state(node).doc
            keys = presence_keys(node, doc)
        origin = origin_for(doc, team)
        try:
            key = webauthn.verify_login(
                origin=origin,
                challenge=challenge,
                client=body.client,
                authenticator=body.authenticator,
                signature=body.signature,
                public_keys={k: b64url_decode(public) for k, (_, public) in keys.items()},
                rp_ids=rp_ids_of(doc),
            )
        except webauthn.LoginError as exc:
            raise HTTPException(401, f"sign-in refused: {exc}") from exc
        person, public_key = keys[key]
        if not any(doc["roles"].get(person, {}).values()):
            raise HTTPException(403, f"{person} holds no role in {team}")
        return Login(team, person, key), origin, public_key

    def learn(body: LoginIn, login_: Login, public_key: str) -> None:
        with lock:
            current = home.load()
            known = current.credentials.get(body.credential_id)
            if known is None:
                # The credential id is not signed: learn it only when it is new, so a
                # login never remaps another person's credential.
                current.credentials[body.credential_id] = Credential(
                    login_.key, login_.person, public_key
                )
                home.save(current)
            elif known.key != login_.key:
                raise HTTPException(401, "sign-in refused: this credential is another key's")

    def open_session(request: Request, response: Response, origin: str, *found: Login) -> None:
        token = logins.mint(*found, device=request.headers.get("user-agent", ""))
        set_cookie(response, token, logins.ttl_s, origin)

    @app.post("/api/t/{team}/login/options")
    def login_options(team: str) -> dict[str, Any]:
        doc = team_doc(team)
        origin = origin_for(doc, team)
        challenge = new_ceremony(team)
        options = webauthn.challenge_options(origin, challenge, [], rp_ids_of(doc))
        return {"team": team, "publicKey": options}

    @app.post("/api/t/{team}/login")
    def login(team: str, body: LoginIn, request: Request, response: Response) -> dict[str, Any]:
        challenge = take_ceremony(body, team)
        found, origin, public_key = verified(team, challenge, body)
        learn(body, found, public_key)
        open_session(request, response, origin, found)
        return {"team": team, "person": found.person, "key": found.key}

    @app.post("/api/login/options")
    def any_login_options() -> dict[str, Any]:
        origin = config().hosted
        if origin is None:
            raise HTTPException(404, "this node is not hosted: open the link the agatha CLI prints")
        challenge = new_ceremony(None)
        return {"publicKey": webauthn.challenge_options(origin, challenge, [], shared_rp_ids())}

    @app.post("/api/login")
    def any_login(body: LoginIn, request: Request, response: Response) -> dict[str, Any]:
        """One button: the browser offers the passkeys of this host, and the one picked
        opens a session in every team where it is an active key of a person with a role."""
        challenge = take_ceremony(body, None)
        found: list[tuple[Login, str, str]] = []
        refusals: list[HTTPException] = []
        for team in sorted(config().teams):
            try:
                found.append(verified(team, challenge, body))
            except HTTPException as exc:
                refusals.append(exc)
        if not found:
            roleless = [r for r in refusals if r.status_code == 403]
            if roleless:
                raise roleless[0]
            raise HTTPException(
                401, "sign-in refused: this passkey is not a key of any team on this server"
            )
        for login_, _, public_key in found:
            learn(body, login_, public_key)
        open_session(request, response, found[0][1], *(login_ for login_, _, _ in found))
        return {"logins": [{"team": x.team, "person": x.person, "key": x.key} for x, _, _ in found]}

    @app.post("/api/logout")
    def logout(request: Request, response: Response) -> dict[str, Any]:
        logins.end(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
        return {"signed_out": True}

    def signed_in(request: Request) -> str:
        token = request.cookies.get(COOKIE)
        if config().hosted is not None and logins.of_request(request, token):
            return str(token)
        if config().hosted is None and logins.local_of_request(request, token):
            return str(token)
        raise HTTPException(401, "sign in with your passkey")

    @app.get("/api/account/sessions")
    def account_sessions(request: Request) -> dict[str, Any]:
        return {"sessions": logins.listed(signed_in(request))}

    @app.delete("/api/account/sessions/{session_id}")
    def revoke_account_session(session_id: str, request: Request) -> dict[str, Any]:
        token = signed_in(request)
        if not logins.revoke(token, session_id):
            raise HTTPException(404, f"no signed-in device {session_id}")
        return {"revoked": session_id}


def set_cookie(response: Response, token: str, max_age: int, origin: str) -> None:
    """The account session's cookie, renewed with the session on each use (`api.py`)."""
    response.set_cookie(
        COOKIE,
        token,
        max_age=max_age,
        path="/",
        secure=origin.startswith("https://"),
        httponly=True,
        samesite="strict",
    )
