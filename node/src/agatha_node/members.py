"""The Settings view of a team: members, roles and keys, and the drafts that change them.

Members, what this node's person may sign on them and the warnings of a
revocation are read from core (`agatha_core.members`, decision 0066). The node
adds only what it knows locally: which node and encryption keys are this
node's, which passkeys its credential map can ask the browser for, the titles
of the scopes, and the person drafts waiting for a signature. Every change is
a person draft signed on the Sign page with a passkey (CLAUDE.md, invariant 4):
`person.added`, `role.granted`, `role.revoked` and `key.revoked` through
`POST /api/t/{team}/drafts`; a presence key's `key.registered` only from a
passkey registration (`agatha_node.passkeys`), and node and encryption keys
from the CLI. No agent-facing route drafts any of them (invariant 5).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from agatha_core.catalog import CATALOG
from agatha_core.members import (
    key_actions,
    key_revocation_warnings,
    log_scope,
    members,
    person_actions,
    role_revocation_warnings,
    role_scopes,
    team_actions,
)
from agatha_core.store import EventStore

from agatha_node import drafts
from agatha_node.config import Config, Credential
from agatha_node.inbox import ActionRefused

ACTIONS = ("person.added", "role.granted", "role.revoked", "key.revoked", "team.origin_added")
ACCESS = (*ACTIONS, "key.registered")
# Person ids from the web: key ids are made from them (`k_<person>_...`).
PERSON_ID = re.compile(r"p_[a-z0-9][a-z0-9_-]{0,60}")


def concerns(draft: drafts.Draft, doc: Mapping[str, Any]) -> str | None:
    """The person an access draft is about, or None for other drafts."""
    if draft.body["type"] not in ACCESS:
        return None
    data = draft.body["data"]
    if draft.body["type"] == "key.revoked":
        key = doc["keys"].get(data.get("key"))
        return str(key["person"]) if key is not None else None
    return str(data["person"])


def waiting(drafts_: Iterable[drafts.Draft], doc: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Unsigned access drafts, with the person each is about, in the order they were made."""
    return [
        {
            "id": d.id,
            "short": d.short,
            "type": d.body["type"],
            "data": d.body["data"],
            "person": concerns(d, doc),
        }
        for d in drafts_
        if d.body["type"] in ACCESS
    ]


def _scope(scope: str, doc: Mapping[str, Any]) -> dict[str, Any]:
    initiative = doc["initiatives"].get(scope)
    return {"scope": scope, "title": initiative.get("title") if initiative else None}


def _passkey_details(
    key: Mapping[str, Any], local: Mapping[str, Credential], store: EventStore | None
) -> dict[str, Any]:
    details: dict[str, Any] = {}
    credential = local.get(key["key"]) if key["key_class"] == "presence" else None
    if credential is not None and credential.name is not None:
        details["name"] = credential.name
    if credential is not None and credential.rp_id is not None:
        details["rp_id"] = credential.rp_id
    stored = store.get(key["registered_by"]) if store is not None else None
    if stored is not None and stored.event is not None:
        details["added_ms"] = stored.event["clock"]["ms"]
    return details


def view(
    doc: Mapping[str, Any],
    person: str,
    config: Config,
    drafts_: Iterable[drafts.Draft],
    store: EventStore | None = None,
) -> dict[str, Any]:
    """The log's members as the Settings page shows them to this node's `person`.

    A team (project) log or an organization log: `kind` says which, and its
    log-wide scope is `team` or `organization` (spec 08, "Events"). Each
    member's `roles` are `{scope, title, role, warnings}` (log scope first, then
    initiatives), each key adds `actions`, `warnings`, `this_node` (a node or
    encryption key of this node) and `on_this_node` (a passkey in this node's
    credential map, with the `name` and `rp_id` this node stored at its
    registration, decision 814b489f) and `added_ms` (the clock of its
    `key.registered`, read from `store`), and `actions` says whether `person`
    may register a passkey of that member (an invitation).
    """
    scope_ = log_scope(doc)
    log = doc[scope_]
    order = [scope_, *doc["initiatives"]]
    local = {c.key: c for c in config.credentials.values()}
    shown = []
    for member in members(doc):
        held = member["roles"]
        roles = [
            {
                **_scope(scope, doc),
                "role": role,
                "warnings": role_revocation_warnings(doc, member["person"], role, scope),
            }
            for scope in sorted(held, key=lambda s: order.index(s) if s in order else len(order))
            for role in held[scope]
        ]
        keys = [
            {
                **key,
                "actions": key_actions(doc, key["key"], person),
                "warnings": key_revocation_warnings(doc, key["key"]),
                "this_node": key.get("node") == config.node,
                "on_this_node": key["key_class"] == "presence" and key["key"] in local,
                **_passkey_details(key, local, store),
            }
            for key in member["keys"]
        ]
        shown.append(
            {
                **member,
                "roles": roles,
                "keys": keys,
                "actions": person_actions(doc, member["person"], person),
            }
        )
    return {
        "team": log["id"],
        "kind": scope_,
        "name": log["name"],
        "person": person,
        "node": config.node,
        "actions": team_actions(doc, person),
        "roles": list(CATALOG.roles),
        "role_scopes": [_scope(s, doc) for s in role_scopes(doc, person)],
        # Where passkeys of this log sign: a server is added by adding its origin.
        "origins": list(log.get("webauthn_origins", [])),
        "members": shown,
        "drafts": waiting(drafts_, doc),
    }


def check_action(
    doc: Mapping[str, Any],
    person: str,
    type_: str,
    data: Mapping[str, Any],
    drafts_: Iterable[drafts.Draft],
) -> None:
    """Refuse an access draft that `person` may not sign, per core, or that repeats one.

    A role may be granted to a person whose `person.added` is still a draft of
    `person`: drafts are signed in the order they were made.
    """
    try:
        drafts.check_person_draft(type_, data)
    except drafts.DraftError as exc:
        raise ActionRefused(422, str(exc)) from exc
    mine = [d for d in drafts_ if d.person == person]
    for draft in mine:
        if draft.body["type"] == type_ and draft.body["data"] == dict(data):
            raise ActionRefused(409, f"draft {draft.short} is the same: sign or discard it first")
    if type_ == "person.added":
        if not team_actions(doc, person):
            raise ActionRefused(403, f"{person} is not an admin of the team")
        added = data["person"]
        if PERSON_ID.fullmatch(added) is None:
            raise ActionRefused(422, f"a person id has the form p_<name>, not {added!r}")
        if added in doc["persons"] or any(
            d.body["type"] == type_ and d.body["data"]["person"] == added for d in mine
        ):
            raise ActionRefused(409, f"{added} is a member already")
    elif type_ in ("role.granted", "role.revoked"):
        scope, member, role = data["scope"], data["person"], data["role"]
        if scope not in role_scopes(doc, person):
            raise ActionRefused(403, f"{person} is not an admin of scope {drafts.short_id(scope)}")
        adding = any(
            d.body["type"] == "person.added" and d.body["data"]["person"] == member for d in mine
        )
        if member not in doc["persons"] and not (type_ == "role.granted" and adding):
            raise ActionRefused(409, f"{member} is not a member of the team")
        held = role in doc["roles"].get(member, {}).get(scope, [])
        if type_ == "role.granted" and held:
            raise ActionRefused(409, f"{member} holds {role} there already")
        if type_ == "role.revoked" and not held:
            raise ActionRefused(409, f"{member} does not hold {role} there")
    elif type_ == "key.revoked":
        key = data["key"]
        if key not in doc["keys"]:
            raise ActionRefused(409, f"no key {key} in this team")
        if "revoked_by" in doc["keys"][key]:
            raise ActionRefused(409, f"key {key} is revoked already")
        if not key_actions(doc, key, person):
            raise ActionRefused(403, f"{person} cannot revoke {key}")
    elif type_ == "team.origin_added":
        if not team_actions(doc, person):
            raise ActionRefused(403, f"{person} is not an admin of the team")
        origin = data["origin"]
        if origin in doc[log_scope(doc)].get("webauthn_origins", []):
            raise ActionRefused(409, f"{origin} is an origin of this log already")
    elif type_ == "key.registered":
        raise ActionRefused(
            403,
            "a passkey is registered by creating it (Settings or an invitation),"
            " a node or encryption key with `agatha key register`",
        )
    else:
        allowed = ", ".join(ACTIONS)
        raise ActionRefused(403, f"settings draft only {allowed}, not {type_}")
