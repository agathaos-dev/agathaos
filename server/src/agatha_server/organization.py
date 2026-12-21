"""Organization admin views of the open server (docs/specs/07-hosted.md, "Open server:
one organization, N projects"; docs/decisions/0146).

The server holds its organization's log and every project log as teams of its
node. A person signs in to the organization log with a passkey (the login of
`agatha_node.login`, at `/api/t/{org}/login`) and reads, as an organization
admin or observer:

    GET  /api/o/{org}/admin                      the organization: name, projects (with
                                           whether this server holds their log),
                                           people with their roles and keys
    GET  /api/o/{org}/admin/replication          per project, the organization events it
                                           lacks a replica of (`agatha_node.replicas`)

An admin drafts replicas and signs them, across the project logs, with one
passkey assertion (SPEC section 3, "Batch signatures", "Across logs"):

    POST /api/o/{org}/admin/replicas             {person, projects}: drafts of the replicas
                                           the signed-in person signs: an admin's of
                                           `person`, or their own node and encryption
                                           keys (`person` themselves)
    POST /api/o/{org}/admin/sign/batch/options   {drafts}: assertion options, challenge
                                           SHA-256(M_B) over the drafts of every log
    POST /api/o/{org}/admin/drafts/batch/signature
                                           {drafts, credential_id, client,
                                           authenticator, signature}: the events,
                                           stored log by log in signing order

Every change is a person draft signed with a passkey: the server signs nothing
for people (invariant 4) and no agent route reaches these (invariant 5). The
API token acts for the node's own person, as everywhere on the node.
"""

from __future__ import annotations

import secrets
import threading
from collections.abc import Callable
from contextlib import ExitStack
from typing import Any

from agatha_core.ids import batch_challenge
from agatha_core.validate import Status
from agatha_node import batch, drafts, login, replicas, webauthn
from agatha_node.access import AccountSessions, bearer_token
from agatha_node.api import ConfigCache
from agatha_node.config import Home
from agatha_node.emit import wall_ms
from agatha_node.team import TeamNode, fresh_state, team_doc
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

STATUS_CODES = {Status.VALID: 201, Status.PENDING: 202, Status.INVALID: 422}
READERS = ("admin", "observer")  # organization roles that read the admin views


class ReplicasIn(BaseModel):
    person: str
    projects: list[str]


class BatchIn(BaseModel):
    drafts: list[str]


class BatchAssertionIn(BatchIn):
    credential_id: str
    client: str
    authenticator: str
    signature: str


def add_routes(
    app: FastAPI,
    home: Home,
    logins: AccountSessions,
    now_ms: Callable[[], int] = wall_ms,
) -> None:
    lock = threading.Lock()
    # The config, read again only when config.toml changes, and each log's projection
    # read once per request (docs/decisions/0184).
    configs = ConfigCache(home)

    def org_doc(org: str) -> dict[str, Any]:
        found = None
        if replicas.is_organization(org):
            found = team_doc(home, configs.get(), org, now_ms)
        if found is None:
            raise HTTPException(404, f"organization {org} is not on this server")
        return found

    def log_doc(team: str) -> dict[str, Any]:
        found = team_doc(home, configs.get(), team, now_ms)
        if found is None:
            raise HTTPException(404, f"{team} is not on this server")
        return found

    def acting(request: Request, org: str) -> str:
        """The person a request acts for in the organization log: the node's person
        with the API token, else the person signed in to it."""
        config = configs.get()
        token = bearer_token(request)
        if token is not None and secrets.compare_digest(token.encode(), config.api_token.encode()):
            return config.teams[org].person
        signed_in = logins.of_request(request, request.cookies.get(login.COOKIE))
        found = next((x for x in signed_in if x.team == org), None)
        if found is None:
            raise HTTPException(401, "sign in to the organization with your passkey")
        return found.person

    def holding(doc: dict[str, Any], person: str, roles: tuple[str, ...]) -> bool:
        held = doc["roles"].get(person, {}).get("organization", [])
        return any(role in held for role in roles)

    def reader(request: Request, org: str) -> tuple[str, dict[str, Any]]:
        doc = org_doc(org)
        person = acting(request, org)
        if not holding(doc, person, READERS):
            raise HTTPException(403, f"{person} is not an admin or observer of {org}")
        return person, doc

    @app.get("/api/o/{org}/admin")
    def organization(org: str, request: Request) -> dict[str, Any]:
        _, doc = reader(request, org)
        config = configs.get()
        people = {
            person: {
                "name": entry.get("name"),
                "roles": doc["roles"].get(person, {}),
                "keys": sorted(
                    (
                        {
                            "key": key,
                            "key_class": k["key_class"],
                            "revoked": "revoked_by" in k,
                        }
                        for key, k in doc["keys"].items()
                        if k["person"] == person
                    ),
                    key=lambda k: str(k["key"]),
                ),
            }
            for person, entry in sorted(doc["persons"].items())
        }
        projects = {
            project: {**entry, "on_server": project in config.teams}
            for project, entry in sorted(doc["projects"].items())
        }
        return {
            "organization": org,
            "name": doc["organization"].get("name"),
            "projects": projects,
            "people": people,
        }

    @app.get("/api/o/{org}/admin/replication")
    def replication(org: str, request: Request) -> dict[str, Any]:
        reader(request, org)
        return replicas.status(home, configs.get(), org)

    @app.post("/api/o/{org}/admin/replicas", status_code=201)
    def make_replicas(org: str, body: ReplicasIn, request: Request) -> dict[str, Any]:
        doc = org_doc(org)
        signer = acting(request, org)
        if signer != body.person and not holding(doc, signer, ("admin",)):
            raise HTTPException(403, f"{signer} is not an admin of {org}")
        config = configs.get()
        try:
            with lock:
                made = replicas.draft_replicas(
                    home, config, org, body.person, body.projects, signer, now_ms
                )
        except replicas.ReplicationRefused as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        return {"drafts": [summary(d) for d in made], "batch": sorted(str(d.id) for d in made)}

    def summary(draft: drafts.Draft) -> dict[str, Any]:
        return drafts.summary(home, draft, log_doc(draft.team))

    def planned(org: str, draft_ids: list[str], request: Request) -> list[batch.Batch]:
        org_doc(org)
        person = acting(request, org)
        try:
            parts = replicas.plan_across(home, person, draft_ids)
        except batch.BatchRefused as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        for part in parts:
            doc = log_doc(part.team)
            if replicas.organization_of(doc) != org and part.team != org:
                raise HTTPException(404, f"{part.team} is not a log of {org}")
        return parts

    def origin_of(parts: list[batch.Batch]) -> str:
        """The hosted origin, which every log of the batch must list."""
        origin = configs.get().hosted
        if origin is None:
            raise HTTPException(404, "this node is not hosted")
        for part in parts:
            doc = log_doc(part.team)
            if origin not in doc["team" if "team" in doc else "organization"]["webauthn_origins"]:
                raise HTTPException(409, f"{origin} is not a WebAuthn origin of {part.team}")
        return origin

    def shared_rp_ids(parts: list[batch.Batch]) -> list[str]:
        """The RP IDs every log of the batch has (SPEC section 6, "Team RP IDs"): one
        assertion is verified in each log, so its RP ID must be one of each's."""
        shared: list[str] | None = None
        for part in parts:
            doc = log_doc(part.team)
            header = doc["team" if "team" in doc else "organization"]
            rp_ids = [str(r) for r in header.get("webauthn_rp_ids", [])]
            shared = rp_ids if shared is None else [r for r in shared if r in rp_ids]
        return shared or []

    def ids_of(parts: list[batch.Batch]) -> list[str]:
        return sorted(i for part in parts for i in part.ids)

    @app.post("/api/o/{org}/admin/sign/batch/options")
    def batch_options(org: str, body: BatchIn, request: Request) -> dict[str, Any]:
        parts = planned(org, body.drafts, request)
        origin = origin_of(parts)
        person = parts[0].person
        credential_ids = sorted(
            cid for cid, c in configs.get().credentials.items() if c.person == person
        )
        ids = ids_of(parts)
        options = webauthn.challenge_options(
            origin, batch_challenge(ids), credential_ids, shared_rp_ids(parts)
        )
        return {
            "drafts": [summary(d) for part in parts for d in part.drafts],
            "batch": ids,
            "publicKey": options,
        }

    @app.post("/api/o/{org}/admin/drafts/batch/signature")
    def batch_signature(org: str, body: BatchAssertionIn, request: Request) -> JSONResponse:
        with lock:
            parts = planned(org, body.drafts, request)
            person = parts[0].person
            config = configs.get()
            credential = config.credentials.get(body.credential_id)
            if credential is None or credential.person != person:
                raise HTTPException(403, f"this passkey is not one of {person}'s")
            with ExitStack() as stack:  # each log opened once for the check and the submit
                nodes = [stack.enter_context(TeamNode(home, p.team, config, now_ms)) for p in parts]
                for part, node in zip(parts, nodes, strict=True):
                    # An active presence key of the person in every log.
                    keys = login.presence_keys(node, fresh_state(node).doc)
                    if keys.get(credential.key, ("", ""))[0] != person:
                        raise HTTPException(
                            403,
                            f"{credential.key} is not an active passkey of {person} in {part.team}",
                        )
                signature = replicas.signature_across(
                    parts, credential.key, body.signature, body.authenticator, body.client
                )
                results = []
                for part, node in zip(parts, nodes, strict=True):
                    outcomes = batch.submit(home, node, part, signature)
                    results += [{"team": part.team, **o.to_doc()} for o in outcomes]
        # The first part's first event is always submitted, so a status is always there.
        statuses = {r["status"] for r in results}
        worst = next(s for s in (Status.INVALID, Status.PENDING, Status.VALID) if s in statuses)
        return JSONResponse(
            {"organization": org, "batch": signature["batch"], "results": results},
            status_code=STATUS_CODES[worst],
        )
