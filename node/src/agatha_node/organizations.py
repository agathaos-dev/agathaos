"""Creating organizations and projects on a node (docs/specs/08-organizations-and-projects.md;
docs/decisions/0147).

Every step is a person draft, signed with a passkey on the Sign or Register page
(CLAUDE.md, invariant 4); no agent route reaches these (invariant 5).

- **An organization** starts like a team: a pending `organization.created`
  (`drafts.create_team`) for its founder, who becomes its admin, with a log
  remote they own. The founder's passkey is created on the Register page, or one
  already registered through this node is reused (`passkey`), so the same
  passkey signs in every log of the organization.
- **A project** is a `project.created` in the organization log, drafted for an
  organization admin, plus its log: a new one (a pending `team.created` naming
  the organization and the `project.created` draft, with the admin's passkey as
  its initial key), or an existing team log linked by `team.organization_set`
  (spec 08, "Migration", step 3). Both drafts are made at once: the second names
  the first's id, which is fixed when it is drafted.
- **Importing a project's people** into the organization log (spec 08,
  "Migration", step 2): a `person.added` and the active presence keys of each
  person of the project the organization lacks. They are originals, not
  replicas, so each is signed alone (SPEC section 3, "Batch signatures": a batch
  signs access events only when they carry `replicates`; decision 840c1d0e,
  alternative 1). Node and encryption keys are registered by their own person.

Routes, behind a web session, the API token, or a login on a hosted node:

    POST /api/organizations          {organization, name, person, log_remote,
                                     origins?, passkey?, adopt_keys?}: the pending creation;
                                     `page` says where it is signed (local nodes only)
    POST /api/o/{org}/projects       {name, repos, project?, log_remote? | team?}:
                                     the drafts of a project, for the acting person
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import Any

from agatha_core.catalog import CATALOG
from agatha_core.members import presence_keys, team_actions
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel

from agatha_node import drafts
from agatha_node.config import Config, ConfigError, Home, check_organization
from agatha_node.emit import wall_ms
from agatha_node.login import registered_public_key
from agatha_node.sync import SyncError
from agatha_node.team import TeamNode, adopt_keys, check_new_team, fresh_state, log_header


class OrganizationError(Exception):
    """An organization or project that cannot be drafted; `status` for HTTP."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def slug(name: str, prefix: str) -> str:
    """`prefix` and a lowercase slug of `name`, e.g. `tm_payments_api`."""
    found = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if not found:
        raise OrganizationError(422, "the name has no letters or digits for an id: pass one")
    return prefix + found


def log_label(remote: str) -> str:
    """The `log` label of `project.created`: the last two parts of the remote, without
    `.git` (`example-org/agatha-log`). Never the URL: remotes stay in node config."""
    parts = [p for p in re.split(r"[/:]", remote.removesuffix("/")) if p]
    label = "/".join(parts[-2:]).removesuffix(".git")
    return label or remote


def own_passkey(config: Config, person: str, doc: Mapping[str, Any] | None) -> dict[str, str]:
    """`initial_key` from a passkey registered through this node: of `person`, and when
    `doc` is given, an active presence key of theirs in that log. Empty when none."""
    active = presence_keys(doc, person) if doc is not None else None
    for credential in sorted(config.credentials.values(), key=lambda c: c.key):
        if credential.person == person and (active is None or credential.key in active):
            return {"key": credential.key, "public_key": credential.public_key}
    return {}


def create_organization(
    home: Home,
    organization: str,
    name: str,
    person: str,
    log_remote: str,
    origins: Sequence[str],
    passkey: str | None = None,
    now_ms: Callable[[], int] = wall_ms,
    adopt: bool = False,
) -> drafts.Draft:
    """The pending `organization.created` of `person`, its founder. With `passkey` (a
    key id registered through this node), it is ready to sign; without, its passkey
    is created on the Register page.

    With `adopt`, the organization uses this node's own keys, those its teams without
    an organization sign with (`team.adopt_keys`): a team that will join it as a
    project (spec 08, "Migration") keeps the node key registered in its log.
    Without, the organization gets new keys when it is founded."""
    try:
        check_organization(organization)
        check_new_team(home, organization, log_remote)
    except (ConfigError, SyncError) as exc:
        raise OrganizationError(409, str(exc)) from exc
    config = home.load()
    initial = None
    if passkey is not None:
        found = [c for c in config.credentials.values() if c.key == passkey and c.person == person]
        if not found:
            raise OrganizationError(404, f"no passkey {passkey} of {person} on this node")
        initial = {"key": found[0].key, "public_key": found[0].public_key}
    if adopt:
        adopt_keys(home, config, organization)
    try:
        return drafts.create_team(
            home,
            organization,
            name,
            person,
            log_remote,
            list(origins),
            config.node,
            now_ms(),
            "organization.created",
            None,
            initial,
        )
    except drafts.DraftError as exc:
        raise OrganizationError(422, str(exc)) from exc


def _organization_doc(
    home: Home, config: Config, organization: str, person: str, now_ms: Callable[[], int]
) -> dict[str, Any]:
    """The organization log's state, when `person` is an admin there who can sign."""
    if not CATALOG.is_organization_id(organization) or organization not in config.teams:
        raise OrganizationError(404, f"organization {organization} is not on this node")
    with TeamNode(home, organization, config, now_ms) as org:
        doc = fresh_state(org).doc
    if not team_actions(doc, person):
        raise OrganizationError(
            403, f"{person} is not an admin of {organization} with a passkey that signs"
        )
    return doc


def create_project(
    home: Home,
    organization: str,
    person: str,
    name: str,
    repos: Sequence[str],
    project: str | None = None,
    log_remote: str | None = None,
    team: str | None = None,
    now_ms: Callable[[], int] = wall_ms,
) -> list[drafts.Draft]:
    """The drafts of a project of `organization`, by its admin `person`: its
    `project.created`, then its new log's `team.created` (`log_remote`) or the
    `team.organization_set` of an existing team log on this node (`team`)."""
    if (log_remote is None) == (team is None):
        raise OrganizationError(422, "pass a new log remote or an existing team, not both")
    config = home.load()
    org_doc = _organization_doc(home, config, organization, person, now_ms)
    project = team or project or slug(name, "tm_")
    if project in org_doc["projects"]:
        raise OrganizationError(409, f"{project} is a project of {organization} already")
    for draft in drafts.team_drafts(home, organization):
        if draft.body["type"] == "project.created" and draft.body["data"]["project"] == project:
            raise OrganizationError(409, f"project.created of {project} waits: sign or discard it")
    data: dict[str, Any] = {"project": project, "name": name, "repos": sorted(set(repos))}
    if team is not None:
        if team not in config.teams or CATALOG.is_organization_id(team):
            raise OrganizationError(404, f"team {team} is not on this node")
        with TeamNode(home, team, config, now_ms) as node:
            doc = fresh_state(node).doc
        named = log_header(doc).get("organization")
        if named is not None:
            raise OrganizationError(409, f"{team} is in {named} already")
        data["log"] = log_label(config.teams[team].log_remote)
    else:
        assert log_remote is not None
        try:
            check_new_team(home, project, log_remote)
        except (ConfigError, SyncError) as exc:
            raise OrganizationError(409, str(exc)) from exc
        data["log"] = log_label(log_remote)
    try:
        with TeamNode(home, organization, config, now_ms) as org:
            created = org.draft("project.created", data, None, person)
        assert created.id is not None
        link = {"organization": organization, "project_event": created.id}
        if team is not None:
            with TeamNode(home, team, config, now_ms) as node:
                second = node.draft("team.organization_set", link, None, person)
            return [created, second]
        origins = list(log_header(org_doc)["webauthn_origins"])
        assert log_remote is not None
        second = drafts.create_team(
            home,
            project,
            name,
            person,
            log_remote,
            origins,
            config.node,
            now_ms(),
            "team.created",
            link,
            own_passkey(config, person, org_doc) or None,
        )
    except drafts.DraftError as exc:
        raise OrganizationError(422, str(exc)) from exc
    return [created, second]


def import_people(
    home: Home,
    organization: str,
    team: str,
    person: str,
    now_ms: Callable[[], int] = wall_ms,
) -> list[drafts.Draft]:
    """Drafts, for the organization admin `person`, that add to the organization log the
    persons of `team` it lacks and their active presence keys, each read from the
    event that registered it. Nothing already in the organization, or drafted, twice."""
    config = home.load()
    org_doc = _organization_doc(home, config, organization, person, now_ms)
    if team not in config.teams or CATALOG.is_organization_id(team):
        raise OrganizationError(404, f"team {team} is not on this node")
    waiting = drafts.team_drafts(home, organization)
    added = {d.body["data"]["person"] for d in waiting if d.body["type"] == "person.added"}
    keyed = {d.body["data"]["key"] for d in waiting if d.body["type"] == "key.registered"}
    wanted: list[tuple[str, dict[str, Any]]] = []
    with TeamNode(home, team, config, now_ms) as node:
        doc = fresh_state(node).doc
        for member, entry in sorted(doc["persons"].items()):
            if member not in org_doc["persons"] and member not in added:
                wanted.append(("person.added", {"person": member, "name": entry["name"]}))
            for key in presence_keys(doc, member):
                if key in org_doc["keys"] or key in keyed:
                    continue
                public_key = registered_public_key(node, doc["keys"][key])
                if public_key is None:
                    continue
                key_data = {
                    "key": key,
                    "key_class": "presence",
                    "person": member,
                    "public_key": public_key,
                }
                wanted.append(("key.registered", key_data))
    made = []
    try:
        with TeamNode(home, organization, config, now_ms) as org:
            for type_, data in wanted:
                made.append(org.draft(type_, data, None, person))
    except drafts.DraftError as exc:
        raise OrganizationError(422, str(exc)) from exc
    return made


# -- routes -----------------------------------------------------------------------


class OrganizationIn(BaseModel):
    organization: str
    name: str
    person: str
    log_remote: str
    origins: list[str] = []
    passkey: str | None = None
    adopt_keys: bool = False


class ProjectIn(BaseModel):
    name: str
    repos: list[str]
    project: str | None = None
    log_remote: str | None = None
    team: str | None = None


def add_routes(
    app: FastAPI,
    home: Home,
    config: Callable[[], Config],
    open_team: Callable[[str], AbstractContextManager[TeamNode]],
    draft_access: Callable[[Request], None],
    now_ms: Callable[[], int],
    acting: Callable[[Request, str], str | None],
) -> None:
    access = [Depends(draft_access)]
    lock = threading.Lock()

    def summary(draft: drafts.Draft) -> dict[str, Any]:
        if draft.pending_team:
            return drafts.summary(home, draft)
        with open_team(draft.team) as node:
            return drafts.summary(home, draft, fresh_state(node).doc)

    @app.post("/api/organizations", dependencies=access, status_code=201)
    def new_organization(body: OrganizationIn, request: Request) -> dict[str, Any]:
        if config().hosted is not None:
            raise HTTPException(403, "an organization is created on its founder's own node")
        origins = body.origins or [str(request.base_url).rstrip("/")]
        try:
            with lock:
                draft = create_organization(
                    home,
                    body.organization,
                    body.name,
                    body.person,
                    body.log_remote,
                    origins,
                    body.passkey,
                    now_ms,
                    body.adopt_keys,
                )
        except OrganizationError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        return {"draft": summary(draft), "page": "sign" if draft.ready else "register"}

    @app.post("/api/o/{org}/projects", dependencies=access, status_code=201)
    def new_project(org: str, body: ProjectIn, request: Request) -> dict[str, Any]:
        person = acting(request, org)
        if person is None:
            raise HTTPException(401, "sign in to the organization with your passkey")
        try:
            with lock:
                made = create_project(
                    home,
                    org,
                    person,
                    body.name,
                    body.repos,
                    body.project,
                    body.log_remote,
                    body.team,
                    now_ms,
                )
        except OrganizationError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        return {"drafts": [summary(d) for d in made]}
