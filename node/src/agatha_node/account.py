"""Drafts kept by a person's hosted account (decision bc23c925; docs/decisions/0162).

A person with a hosted account has their drafts kept by that account, so a draft an
agent built on their laptop is signed from the hosted page on any device signed in
to it, one by one or in a batch (decision 0113). Drafts stay unsigned and outside
the log (invariant 2): only a passkey assertion over the event turns one into an
event, on whichever node the person signs it, and the event reaches the other
nodes through the log as any other.

The account is the hosted node's draft store: a draft pushed there is a draft of
its person like those made on the hosted page, in the same per-person chain
(decision 0139), sealed at rest for that person (`drafts.seal_key`), and its id
does not change, so every device shows the same short id.

Node side. A team config naming an account (`agatha account set <origin>`):

- `sync` pushes the person's drafts not yet kept there and mirrors the account's
  chain of that person, in its order, with `kept_by` naming the account: drafts
  signed or discarded at the account leave this node, drafts made at the account
  or on another node arrive, so a new draft here chains after all of them.
  Drafts whose event this node already stores are dropped first. `agatha serve`
  runs it after each git sync; `agatha account sync` runs it once.
- `discard` of a kept draft discards it at the account, which rebuilds the later
  ones (decision 0036), and mirrors the result.

Server side (hosted nodes only), behind a node-key signature as the relay's
(`relay.parse_auth`), over the team, method, path, time and the body's SHA-256,
by a registered, unrevoked node key of a person who holds a role in the team:

    POST   /api/t/{team}/account/drafts         {drafts: [body, ...]}: keep the new
                                                 ones; -> {origin, drafts}: the
                                                 person's chain, in signing order
    DELETE /api/t/{team}/account/drafts/{id}    discard (and rebuild the later ones)
                                                 -> {origin, drafts, discarded}

A push is refused whole (422) if one body is not an unsigned person event of the
key's person in the team, so a node never drops a draft the account did not take.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any

import httpx2
from agatha_core.ids import compute_id
from agatha_core.store import LogStore
from agatha_core.validate import Status
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from agatha_node import drafts
from agatha_node.config import Config, ConfigError, Home, key_id_for
from agatha_node.relay import SCHEME, SKEW_MS, check_relay_url, parse_auth
from agatha_node.team import TeamNode, fresh_state, log_header

PATH = "/api/t/{team}/account/drafts"
PUSH_MAX = 100  # drafts in one push
TIMEOUT_S = 10.0

log = logging.getLogger("agatha.account")

# (method, url, headers, body) -> (status, JSON answer)
Send = Callable[[str, str, Mapping[str, str], bytes], tuple[int, Any]]


class AccountError(Exception):
    """The account cannot be reached, or refused the request."""


class AccountAuthError(Exception):
    """A request is not signed by an active node key of a person of the team."""


# -- authentication ------------------------------------------------------------


def auth_message(team: str, method: str, path: str, key: str, ms: int, body: bytes) -> bytes:
    digest = hashlib.sha256(body).hexdigest()
    return f"agatha-account\n{team}\n{method.upper()} {path}\n{key}\n{ms}\n{digest}".encode()


def auth_header(
    team: str,
    method: str,
    path: str,
    key: str,
    private_key: Ed25519PrivateKey,
    ms: int,
    body: bytes,
) -> str:
    """The `Authorization` value of an account request signed by a node key."""
    from agatha_core.encoding import b64url_encode

    signature = private_key.sign(auth_message(team, method, path, key, ms, body))
    return f"{SCHEME} key={key}, ms={ms}, sig={b64url_encode(signature)}"


def check_auth(
    header: str | None,
    team: str,
    method: str,
    path: str,
    body: bytes,
    doc: Mapping[str, Any],
    store: LogStore,
    now_ms: int,
) -> str:
    """The person whose node key signed the request; AccountAuthError otherwise."""
    from agatha_core.crypto import ed25519_public_key
    from agatha_core.encoding import b64url_decode

    parsed = parse_auth(header)
    if parsed is None:
        raise AccountAuthError(f"account requests need Authorization: {SCHEME} key=, ms=, sig=")
    key, ms, signature = parsed
    if abs(now_ms - ms) > SKEW_MS:
        raise AccountAuthError("the signed time is too far from the server's clock")
    key_doc = doc["keys"].get(key)
    if key_doc is None or key_doc["key_class"] != "node" or "revoked_by" in key_doc:
        raise AccountAuthError(f"{key} is not a registered node key of team {team}")
    registered = store.get(key_doc["registered_by"])
    assert registered is not None and registered.event is not None
    public = ed25519_public_key(b64url_decode(registered.event["data"]["public_key"]))
    try:
        public.verify(signature, auth_message(team, method, path, key, ms, body))
    except InvalidSignature as exc:
        raise AccountAuthError("the signature does not verify") from exc
    person = str(key_doc["person"])
    if not any(doc["roles"].get(person, {}).values()):
        raise AccountAuthError(f"{person} holds no role in team {team}")
    return person


def _stored(store: LogStore, draft_id: str | None) -> bool:
    """The draft's event is in the store (valid or pending): it was signed."""
    if draft_id is None:
        return False
    found = store.get(draft_id)
    return found is not None and found.status is not Status.INVALID


# -- server routes ---------------------------------------------------------------


def add_routes(
    app: FastAPI,
    home: Home,
    config: Callable[[], Config],
    open_team: Callable[[str], AbstractContextManager[TeamNode]],
    now_ms: Callable[[], int],
) -> None:
    """The account routes; they answer only on a hosted node."""

    def chain(node: TeamNode, person: str) -> dict[str, Any]:
        """The person's drafts kept here, in signing order; drafts whose event the
        log holds already (signed on another node) are dropped first."""
        for draft in drafts.person_drafts(home, node.team, person):
            if _stored(node.store, draft.id):
                drafts.remove(home, draft)
        kept = drafts.person_drafts(home, node.team, person)
        return {"origin": config().hosted, "drafts": [d.body for d in kept]}

    # The routes read the body on the event loop and do the rest, which reads the
    # store, in the threadpool (docs/decisions/0184).

    def authorized(team: str, request: Request, path: str, body: bytes) -> str:
        if config().hosted is None or team not in config().teams:
            raise HTTPException(404, f"no account keeps drafts of team {team} here")
        with open_team(team) as node:
            doc = fresh_state(node).doc
            if not log_header(doc):
                raise HTTPException(404, f"no team {team} on this node")
            try:
                person = check_auth(
                    request.headers.get("authorization"),
                    team,
                    request.method,
                    path,
                    body,
                    doc,
                    node.store,
                    now_ms(),
                )
            except AccountAuthError as exc:
                raise HTTPException(401, str(exc)) from exc
        return person

    @app.post(PATH, include_in_schema=False)
    async def push(team: str, request: Request) -> JSONResponse:
        raw = await request.body()
        return await run_in_threadpool(pushed_drafts, team, request, raw)

    def pushed_drafts(team: str, request: Request, raw: bytes) -> JSONResponse:
        person = authorized(team, request, PATH.format(team=team), raw)
        try:
            pushed = json.loads(raw or b"{}").get("drafts", [])
        except (ValueError, AttributeError) as exc:
            raise HTTPException(422, "send {drafts: [body, ...]}") from exc
        if not isinstance(pushed, list) or len(pushed) > PUSH_MAX:
            raise HTTPException(422, f"send up to {PUSH_MAX} draft bodies in `drafts`")
        try:
            bodies = [drafts.check_kept_body(b, team, person) for b in pushed]
        except drafts.DraftError as exc:
            raise HTTPException(422, str(exc)) from exc
        with open_team(team) as node, drafts.team_lock(home, team):
            known = {d.id for d in drafts.person_drafts(home, team, person)}
            for body in bodies:
                draft_id = compute_id(body)
                if draft_id in known or _stored(node.store, draft_id):
                    continue
                drafts.adopt(home, team, body, now_ms())
                known.add(draft_id)
            return JSONResponse(chain(node, person))

    @app.delete(PATH + "/{draft_id}", include_in_schema=False)
    async def discard(team: str, draft_id: str, request: Request) -> JSONResponse:
        body = await request.body()
        return await run_in_threadpool(discarded, team, draft_id, request, body)

    def discarded(team: str, draft_id: str, request: Request, body: bytes) -> JSONResponse:
        path = PATH.format(team=team) + f"/{draft_id}"
        person = authorized(team, request, path, body)
        with open_team(team) as node:
            found = next(
                (d for d in drafts.person_drafts(home, team, person) if d.id == draft_id), None
            )
            gone: list[str] = []
            if found is not None:
                result = node.discard(found)
                gone = [d.id for d in result.discarded if d.id is not None]
            with drafts.team_lock(home, team):
                return JSONResponse({**chain(node, person), "discarded": gone})


# -- node side -------------------------------------------------------------------


def check_account_origin(origin: str, doc: Mapping[str, Any]) -> str:
    """An account's origin: an http(s) origin that is one of the team's WebAuthn
    origins, where the person's passkeys sign."""
    origin = check_relay_url(origin)
    if origin not in [str(o) for o in log_header(doc).get("webauthn_origins", [])]:
        raise ConfigError(
            f"{origin} is not a WebAuthn origin of this team: passkeys could not sign there"
        )
    return origin


def http_send(method: str, url: str, headers: Mapping[str, str], body: bytes) -> tuple[int, Any]:
    try:
        response = httpx2.request(
            method, url, headers=dict(headers), content=body, timeout=TIMEOUT_S
        )
    except httpx2.HTTPError as exc:
        raise AccountError(f"the account at {url} cannot be reached: {exc}") from exc
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, {"detail": response.text[:200]}


@dataclass
class Synced:
    origin: str
    pushed: list[str] = field(default_factory=list)
    arrived: list[str] = field(default_factory=list)  # made at the account or another node
    left: list[str] = field(default_factory=list)  # signed or discarded at the account
    kept: int = 0


def _request(
    node: TeamNode,
    origin: str,
    method: str,
    path: str,
    doc: Mapping[str, Any],
    send: Send | None = None,
) -> dict[str, Any]:
    body = json.dumps(doc, sort_keys=True).encode()
    key = key_id_for(node.config.node)
    private = node.home.private_key(node.config, node.organization)
    headers = {
        "authorization": auth_header(node.team, method, path, key, private, node.now_ms(), body),
        "content-type": "application/json",
    }
    status, answer = (send or http_send)(method, origin + path, headers, body)
    if status != 200 or not isinstance(answer, dict) or not isinstance(answer.get("drafts"), list):
        detail = answer.get("detail") if isinstance(answer, dict) else answer
        raise AccountError(f"the account at {origin} answered {status}: {detail}")
    return answer


def _mirror(
    node: TeamNode,
    origin: str,
    bodies: list[Any],
    synced: Synced,
    pushed: set[str | None] | None = None,
) -> None:
    """Make this node's drafts of its person the account's chain, in its order; the
    caller holds the team's draft lock. With `pushed` (the drafts the request sent),
    a draft made since, not kept anywhere yet, stays for the next push. A chain the
    node mirrors already is not written again (docs/decisions/0186)."""
    home, team, person = node.home, node.team, node.team_config.person
    mine = drafts.person_drafts(home, team, person)
    if pushed is not None:
        mine = [d for d in mine if d.kept_by is not None or d.id in pushed]
    local = {d.id: d for d in mine}
    kept_ids = [compute_id(b) for b in bodies if isinstance(b, dict)]
    if [d.id for d in mine] == kept_ids and all(
        d.kept_by == origin and d.body == b for d, b in zip(mine, bodies, strict=True)
    ):
        synced.kept = len(kept_ids)
        return
    for draft_id, draft in local.items():
        if draft_id not in kept_ids:
            synced.left.append(draft_id or "")
        drafts.remove(home, draft)
    for draft_id, body in zip(kept_ids, (b for b in bodies if isinstance(b, dict)), strict=True):
        if _stored(node.store, draft_id):
            continue
        try:
            drafts.check_kept_body(body, team, person)
        except drafts.DraftError:
            log.warning("team %s: the account sent a draft that is not %s's", team, person)
            continue
        before = local.get(draft_id)
        created = before.created_ms if before is not None else node.now_ms()
        drafts.adopt(home, team, body, created, kept_by=origin)
        if before is None:
            synced.arrived.append(draft_id)
        synced.kept += 1


def sync(node: TeamNode, send: Send | None = None, origin: str | None = None) -> Synced:
    """Push this node's person's drafts to their account and mirror its chain."""
    origin = origin or node.team_config.account
    if origin is None:
        raise ConfigError(f"team {node.team} names no account: run `agatha account set`")
    synced = Synced(origin)
    person = node.team_config.person
    with drafts.team_lock(node.home, node.team):
        for draft in drafts.person_drafts(node.home, node.team, person):
            if _stored(node.store, draft.id):
                drafts.remove(node.home, draft)
        unpushed = [
            d for d in drafts.person_drafts(node.home, node.team, person) if d.kept_by is None
        ]
    # Not under the lock: making a draft does not wait for the account to answer.
    pushed = {"drafts": [d.body for d in unpushed]}
    answer = _request(node, origin, "POST", PATH.format(team=node.team), pushed, send)
    synced.pushed = [d.id or "" for d in unpushed]
    with drafts.team_lock(node.home, node.team):
        _mirror(node, origin, answer["drafts"], synced, {d.id for d in unpushed})
    return synced


def discard(node: TeamNode, draft: drafts.Draft, send: Send | None = None) -> drafts.Discarded:
    """Discard a kept draft at its account, and mirror what the account kept."""
    assert draft.kept_by is not None and draft.id is not None
    path = PATH.format(team=node.team) + f"/{draft.id}"
    answer = _request(node, draft.kept_by, "DELETE", path, {}, send)
    before = {d.id: d for d in drafts.person_drafts(node.home, node.team, draft.person)}
    synced = Synced(draft.kept_by)
    with drafts.team_lock(node.home, node.team):
        _mirror(node, draft.kept_by, answer["drafts"], synced)
    gone = [before[i] for i in synced.left if i in before]
    return drafts.Discarded(gone, [])


def sync_all(home: Home, send: Send | None = None) -> dict[str, str]:
    """`sync` every team that names an account; an error message per team that failed."""
    config = home.load()
    errors: dict[str, str] = {}
    for team, team_config in sorted(config.teams.items()):
        if team_config.account is None:
            continue
        try:
            with TeamNode(home, team, config) as node:
                sync(node, send)
        except (AccountError, ConfigError, drafts.DraftError) as exc:
            errors[team] = str(exc)
            log.warning("drafts of team %s did not reach the account: %s", team, exc)
    return errors
