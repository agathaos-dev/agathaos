"""What the web's Settings view shows about a team's members, read from a State document.

Pure reads of the State computed by `agatha_core.projection` (decision 0066):
the persons with the roles they hold and their keys, what a person may sign on
them, and what a revocation would leave behind. Authority follows spec section
9 at the end of the log: persons are added by an admin of the team, roles are
granted and revoked by an admin of a scope covering theirs, a presence key is
registered by its person or by an admin of the team, and a key is revoked by
its person or by an admin of the team. Every one of these is a person event,
so the signer also needs a presence key that is registered and not revoked.
Nothing here changes or recomputes the State (CLAUDE.md, invariant 1).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from agatha_core.projection import ORGANIZATION, TEAM, holders

KEY_CLASSES = ("presence", "node", "encryption")
# Roles whose last signer a revocation warns about: without an admin who can sign,
# nobody adds persons, keys or roles again; without a decider, nobody signs decisions.
GUARDED_ROLES = ("admin", "decider")


def log_scope(doc: Mapping[str, Any]) -> str:
    """The log-wide scope of a State: `organization` in an organization log, else `team`."""
    return ORGANIZATION if doc.get("organization") and not doc.get("team") else TEAM


def _active(key: Mapping[str, Any]) -> bool:
    return "revoked_by" not in key


def presence_keys(doc: Mapping[str, Any], person: str) -> list[str]:
    """Ids of `person`'s presence keys registered and not revoked, in id order."""
    return sorted(
        key_id
        for key_id, key in doc["keys"].items()
        if key["person"] == person and key["key_class"] == "presence" and _active(key)
    )


def members(doc: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The persons of the State `doc`, in id order.

    Each is `{person, name, added_by, roles, keys}`: `roles` maps a scope to the
    roles held there at the end of the log, and `keys` lists the person's keys
    (presence, then node, then encryption; by id within a class), each
    `{key, key_class, node?, registered_by, revoked_by?, active}`.
    """
    keys: dict[str, list[dict[str, Any]]] = {}
    for key_id, key in doc["keys"].items():
        keys.setdefault(key["person"], []).append({"key": key_id, **key, "active": _active(key)})
    found = []
    for person, entry in sorted(doc["persons"].items()):
        mine = sorted(
            keys.get(person, []), key=lambda k: (KEY_CLASSES.index(k["key_class"]), k["key"])
        )
        found.append(
            {
                "person": person,
                "name": entry["name"],
                "added_by": entry["added_by"],
                "roles": doc["roles"].get(person, {}),
                "keys": mine,
            }
        )
    return found


def _admin(doc: Mapping[str, Any], person: str, scope: str | None = None) -> bool:
    scope = log_scope(doc) if scope is None else scope
    return person in holders(doc["roles"], ("admin",), scope) and bool(presence_keys(doc, person))


def team_actions(doc: Mapping[str, Any], person: str) -> list[str]:
    """`person.added` when `person` holds admin in the team and has a passkey that signs."""
    return ["person.added"] if _admin(doc, person) else []


def role_scopes(doc: Mapping[str, Any], person: str) -> list[str]:
    """Scopes where `person` may grant and revoke roles: `team` first, then initiatives.

    An admin of the team covers every initiative; an admin of an initiative
    covers that initiative only (spec section 9, "Roles").
    """
    scopes = [log_scope(doc), *doc["initiatives"]]
    return [scope for scope in scopes if _admin(doc, person, scope)]


def person_actions(doc: Mapping[str, Any], person: str, signer: str) -> list[str]:
    """`key.registered` when `signer` may register a presence key of `person`.

    Its person (catalog role `owner`) or an admin of the team; a person's first
    passkey is registered by an admin, as there is none yet to sign it with.
    KeyError for an unknown person.
    """
    if person not in doc["persons"]:
        raise KeyError(person)
    if not presence_keys(doc, signer):
        return []
    return ["key.registered"] if signer == person or _admin(doc, signer) else []


def key_actions(doc: Mapping[str, Any], key_id: str, signer: str) -> list[str]:
    """`key.revoked` when `signer` may revoke an active key: its person or a team admin.

    KeyError for an unknown key.
    """
    key = doc["keys"][key_id]
    if not _active(key) or not presence_keys(doc, signer):
        return []
    return ["key.revoked"] if signer == key["person"] or _admin(doc, signer) else []


def _signers(doc: Mapping[str, Any], role: str, without: str | None = None) -> set[str]:
    """Holders of `role` in the team with a passkey that signs, `without` one key."""
    return {
        person
        for person in holders(doc["roles"], (role,), log_scope(doc))
        if any(
            key_id != without
            and key["person"] == person
            and key["key_class"] == "presence"
            and _active(key)
            for key_id, key in doc["keys"].items()
        )
    }


def key_revocation_warnings(doc: Mapping[str, Any], key_id: str) -> list[str]:
    """What revoking an active key would leave behind, as stable codes.

    For a presence key: `last_presence_key` when its person has no other one
    (they sign nothing until an admin registers a new passkey), then
    `no_admin_left` and `no_decider_left` when nobody else holding that role in
    the team keeps a passkey that signs. Node and encryption keys sign no person
    event: none. KeyError for an unknown key.
    """
    key = doc["keys"][key_id]
    if key["key_class"] != "presence" or not _active(key):
        return []
    person = key["person"]
    if [k for k in presence_keys(doc, person) if k != key_id]:
        return []
    warnings = ["last_presence_key"]
    for role in GUARDED_ROLES:
        if _signers(doc, role) and not _signers(doc, role, without=key_id):
            warnings.append(f"no_{role}_left")
    return warnings


def role_revocation_warnings(
    doc: Mapping[str, Any], person: str, role: str, scope: str
) -> list[str]:
    """`no_admin_left` or `no_decider_left` when `person` is the last holder of
    that role in the team with a passkey that signs; none for other roles and scopes."""
    if scope != log_scope(doc) or role not in GUARDED_ROLES:
        return []
    return [f"no_{role}_left"] if _signers(doc, role) == {person} else []
