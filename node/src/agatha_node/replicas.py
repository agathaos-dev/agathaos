"""Replication of an organization's people, keys and roles into its projects
(docs/specs/08-organizations-and-projects.md, "Replication"; SPEC section 6,
"Replicas"; decision 840c1d0e; docs/decisions/0146).

A node that holds an organization log and project logs of that organization
(the open server holds all of them, docs/specs/07-hosted.md) reads both here.
Core sees one log at a time (invariant 1), so everything that crosses logs is
node-side and never changes a projection:

- **Revocations first.** A key revoked in the organization log is refused for
  the project's sign-ins and signatures at once (`revoked_in_organization`),
  before its replica lands in the project log.
- **Status.** For each project, the organization-log access events it lacks a
  replica of (`status`): those about a person already in the project, and those
  of a person holding an organization role, whose roles reach every project at
  scope `team`.
- **Drafts.** `draft_replicas` drafts the missing replicas, each naming its
  original in `replicates`. A replica of a node or encryption key is registered
  by its own person (SPEC section 9), so it is drafted for that person, never
  for the admin; everything else is drafted for the admin who asks. A person
  approves their drafts across projects with one batch assertion
  (`plan_across`; SPEC section 3, "Batch signatures").

A person who is not in the organization is never replicated: only originals of
the organization log are copied.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from agatha_core.ids import BATCH_MAX, BATCH_MIN
from agatha_core.validate import Status

from agatha_node import batch, drafts
from agatha_node.config import Config, Home
from agatha_node.emit import wall_ms
from agatha_node.team import TeamNode, fresh_state, team_doc

REPLICATED = ("person.added", "key.registered", "key.revoked", "role.granted", "role.revoked")
OWNER_KEY_CLASSES = ("node", "encryption")  # registered by their own person only
ORGANIZATION_PREFIX = "org_"


def is_organization(team: str) -> bool:
    return team.startswith(ORGANIZATION_PREFIX)


def organization_of(doc: Mapping[str, Any]) -> str | None:
    """The organization a project log names (`team.created` or `team.organization_set`)."""
    team = doc.get("team")
    found = team.get("organization") if isinstance(team, Mapping) else None
    return found if isinstance(found, str) else None


def projects_of(home: Home, config: Config, organization: str) -> dict[str, dict[str, Any]]:
    """Project id -> state of the project logs on this node that name `organization`."""
    found = {}
    for team in sorted(config.teams):
        if is_organization(team):
            continue
        with TeamNode(home, team, config) as node:
            doc = fresh_state(node).doc
        if organization_of(doc) == organization:
            found[team] = doc
    return found


def revoked_in_organization(node: TeamNode, doc: Mapping[str, Any]) -> set[str]:
    """Ids of the keys revoked in the organization log of the project `node` holds, when
    this node holds that log; empty otherwise."""
    organization = organization_of(doc)
    if organization is None or organization not in node.config.teams:
        return set()
    org_doc = team_doc(node.home, node.config, organization, node.now_ms)
    keys = org_doc["keys"] if org_doc is not None else {}
    return {key for key, entry in keys.items() if "revoked_by" in entry}


@dataclass(frozen=True)
class Original:
    """An access event of the organization log, as a project log copies it."""

    event: dict[str, Any]
    person: str  # whom it is about
    signer: str  # "admin", or "owner" for a node or encryption key

    @property
    def id(self) -> str:
        return str(self.event["id"])

    def copy_data(self, organization: str) -> dict[str, Any]:
        """The replica's data: the original's, a role at scope `organization` at scope
        `team`, and `replicates` naming the original."""
        data = dict(self.event["data"])
        if self.event["type"] in ("role.granted", "role.revoked"):
            data["scope"] = "team"
        data["replicates"] = {"organization": organization, "event": self.id}
        return data

    def to_doc(self) -> dict[str, Any]:
        return {
            "event": self.id,
            "type": self.event["type"],
            "person": self.person,
            "signer": self.signer,
            "data": self.event["data"],
        }


def originals(org: TeamNode) -> list[Original]:
    """The organization log's access events that projects copy, in canonical order:
    persons, keys and organization-scope roles (an organization's project registry and
    origins stay in its log)."""
    doc = fresh_state(org).doc
    keys = doc["keys"]
    found = []
    for event_id in org.store.canonical_ids():
        stored = org.store.get(event_id)
        if stored is None or stored.event is None or stored.status is not Status.VALID:
            continue
        event = stored.event
        type_, data = event["type"], event["data"]
        if type_ not in REPLICATED:
            continue
        if type_.startswith("role.") and data["scope"] != "organization":
            continue
        if type_ == "key.revoked":
            entry = keys.get(data["key"], {})
            person, key_class = entry.get("person"), entry.get("key_class")
        else:
            person, key_class = data["person"], data.get("key_class")
        if not isinstance(person, str):
            continue
        signer = (
            "owner" if type_ == "key.registered" and key_class in OWNER_KEY_CLASSES else "admin"
        )
        found.append(Original(event, person, signer))
    return found


def organization_people(org_doc: Mapping[str, Any]) -> set[str]:
    """Persons who hold an organization role: replicated into every project."""
    return {person for person, scopes in org_doc["roles"].items() if scopes.get("organization")}


def missing_in(
    project_doc: Mapping[str, Any],
    found: Sequence[Original],
    people: Iterable[str],
) -> list[Original]:
    """The originals about `people` that the project has no replica of and that are
    not in effect there already: a project linked to its organization after the fact
    (spec 08, "Migration") holds its own `person.added` and `key.registered`, which
    are not replicas and stay as they are."""
    wanted = set(people)
    copied = {entry["event"] for entry in project_doc.get("replicas", {}).values()}
    lacking: list[Original] = []
    for original in found:
        if original.person not in wanted or original.id in copied:
            continue
        if not _in_effect(project_doc, original, lacking):
            lacking.append(original)
    return lacking


def _in_effect(
    project_doc: Mapping[str, Any], original: Original, lacking: Sequence[Original]
) -> bool:
    """Whether the project holds what `original` says, by an event of its own."""
    type_, data = original.event["type"], original.event["data"]
    keys = project_doc["keys"]
    if type_ == "person.added":
        return original.person in project_doc["persons"]
    if type_ == "key.registered":
        return data["key"] in keys
    if type_ == "key.revoked":
        return "revoked_by" in keys.get(data["key"], {})
    held = data["role"] in project_doc["roles"].get(original.person, {}).get("team", [])
    if type_ == "role.granted":
        return held
    # A revocation is in effect when the role is not held and no grant of it waits.
    waiting = any(
        o.event["type"] == "role.granted"
        and o.person == original.person
        and o.event["data"]["role"] == data["role"]
        for o in lacking
    )
    return not held and not waiting


def status(home: Home, config: Config, organization: str) -> dict[str, Any]:
    """Per project of `organization` on this node: the originals it lacks a replica of,
    for the persons already in it and the organization's role holders."""
    with TeamNode(home, organization, config) as org:
        org_doc = fresh_state(org).doc
        found = originals(org)
    everywhere = organization_people(org_doc)
    projects = {}
    for project, doc in projects_of(home, config, organization).items():
        present = {p for p in doc["persons"] if p in org_doc["persons"]}
        lacking = missing_in(doc, found, present | everywhere)
        projects[project] = {
            "name": doc["team"].get("name"),
            "persons": sorted(present),
            "missing": [o.to_doc() for o in lacking],
            "revocations_missing": sum(o.event["type"] == "key.revoked" for o in lacking),
        }
    return {"organization": organization, "projects": projects}


class ReplicationRefused(Exception):
    """Replicas that cannot be drafted; `status` is the HTTP status to answer."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def draft_replicas(
    home: Home,
    config: Config,
    organization: str,
    person: str,
    projects: Sequence[str],
    signer: str,
    now_ms: Callable[[], int] = wall_ms,
) -> list[drafts.Draft]:
    """Draft, in each of `projects`, the replicas `signer` signs that bring `person` up
    to date with the organization log: when `signer` is `person`, their own node and
    encryption keys; otherwise, as an admin, the person, their presence keys, their
    organization roles and revocations. A replica already drafted is not made twice."""
    with TeamNode(home, organization, config, now_ms) as org:
        org_doc = fresh_state(org).doc
        found = [o for o in originals(org) if o.person == person]
    if person not in org_doc["persons"]:
        raise ReplicationRefused(404, f"{person} is not a person of {organization}")
    in_org = projects_of(home, config, organization)
    unknown = [p for p in projects if p not in in_org]
    if unknown:
        raise ReplicationRefused(404, f"not projects of {organization} on this node: {unknown}")
    kind = "owner" if signer == person else "admin"
    made = []
    for project in projects:
        waiting = {
            d.body["data"].get("replicates", {}).get("event")
            for d in drafts.team_drafts(home, project)
        }
        lacking = [
            o
            for o in missing_in(in_org[project], found, [person])
            if o.signer == kind and o.id not in waiting
        ]
        if not lacking:
            continue
        with TeamNode(home, project, config, now_ms) as node:
            for original in lacking:
                data = original.copy_data(organization)
                made.append(node.draft(original.event["type"], data, None, signer))
    return made


def plan_across(home: Home, person: str, draft_ids: Sequence[str]) -> list[batch.Batch]:
    """One batch over drafts of several logs (SPEC section 3, "Across logs"): in each
    log the drafts are the first of the person's chain, as `batch.plan` requires, and
    the signature's `batch` lists every id. Raises `batch.BatchRefused`."""
    if not BATCH_MIN <= len(draft_ids) <= BATCH_MAX:
        raise batch.BatchRefused(
            422, f"a batch signs {BATCH_MIN} to {BATCH_MAX} drafts; sign a single draft alone"
        )
    by_team: dict[str, list[str]] = {}
    for draft_id in draft_ids:
        found = drafts.find(home, draft_id)
        if found is None:
            raise batch.BatchRefused(404, f"no draft {draft_id} on this node")
        by_team.setdefault(found.team, []).append(draft_id)
    return [batch.plan(home, team, person, ids, minimum=1) for team, ids in sorted(by_team.items())]


def signature_across(
    planned: Sequence[batch.Batch], key: str, value: str, authenticator: str, client: str
) -> dict[str, Any]:
    """The signature every event of a cross-log batch carries: one `batch` of all ids."""
    ids = sorted(i for b in planned for i in b.ids)
    return {
        "scheme": batch.SCHEME,
        "key": key,
        "batch": ids,
        "value": value,
        "authenticator": authenticator,
        "client": client,
    }
