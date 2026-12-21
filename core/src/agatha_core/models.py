"""Pydantic models for the agatha/v0 envelope and every `data` payload.

Models type what the catalog requires; payloads accept extra fields (the spec
only lists required ones), the envelope does not. Ids are never computed from
models: hashing always uses the received JSON (see `ids`).

Optional fields read by the projection are documented in
`docs/specs/01-core.md` ("Payload conventions"). Rules (`rule.defined`, and
`decision.proposed` in `data.rule` or on its alternatives) are checked by
`rule_problem`: the fields of a known kind, never an unknown kind's (spec section
8, "Rules"; decision 0099). The optional fields of anchors (`line`) are checked by
`anchor_problem` (spec section 7; decision 0104). A task's `implements` and the
`changes` of `task.updated` are checked by `implements_problem` and
`changes_problem` (spec section 6, "Tasks"; decision 0107). The `tasks` of queue
events and a proposal's `basis` are checked by `queue_tasks_problem` and
`basis_problem` (spec section 6, "Queues"; decision 0116). Organization ids, project
events, a project's `repos` and `replicates` are checked by `organization_problem`,
`event_id_problem`, `repos_problem` and `replicates_problem` (spec section 6,
"Organizations and projects"; decision record 0143). The `proposals` of a
confirmation or a dismissal are checked by `proposals_problem`, and a type's
catalog `one_of` groups by `one_of_problem` (spec section 6, "Lists of
proposals"; decision record 0199).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Annotated, Any, ClassVar, Literal, TypeGuard

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)
from pydantic_core import PydanticCustomError

from agatha_core.catalog import CATALOG
from agatha_core.ids import PROPOSALS_MAX, PROPOSALS_MIN, batch_problem, is_event_id
from agatha_core.utc import parse_utc

EventId = Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]
Text = Annotated[str, StringConstraints(min_length=1)]
NonNegative = Annotated[int, Field(ge=0)]
RoleName = Literal["admin", "decider", "dev", "observer", "client"]


def _no_bool(value: object) -> object:
    # Literal[1, 2, 3] accepts True even in strict mode.
    if isinstance(value, bool):
        raise ValueError("must be an integer, not a boolean")
    return value


TraceLevel = Annotated[Literal[1, 2, 3], BeforeValidator(_no_bool)]


def _check_repo(repo: str) -> str:
    # Spec section 7: host plus path, lowercase, without scheme or `.git`.
    if repo != repo.lower() or "://" in repo or repo.endswith(".git") or "/" not in repo:
        raise ValueError("repo must be host/path, lowercase, without scheme or .git")
    return repo


def _check_tool(tool: str) -> str:
    if not CATALOG.is_valid_tool(tool):
        raise ValueError("tool must be a catalog tool or other:<name>")
    return tool


def _check_scope(scope: str) -> str:
    # Roles and decisions are scoped to the log (`team`, or `organization` in an
    # organization log) or to an initiative (spec section 5).
    if scope not in ("team", "organization") and not is_event_id(scope):
        raise ValueError("scope must be 'team', 'organization' or an initiative id")
    return scope


# An origin as a WebAuthn client serializes it in clientDataJSON: scheme, lowercase
# host and an optional port, with no path, query or credentials (spec section 6).
_ORIGIN = re.compile(r"https?://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]{1,5})?")


def _check_origin(origin: str) -> str:
    match = _ORIGIN.fullmatch(origin)
    if match is None or (match.group(2) is not None and int(match.group(2)[1:]) > 65535):
        raise PydanticCustomError(
            "origin", "must be http:// or https://, a lowercase host and an optional port"
        )
    return origin


# A relying party ID: a host in lower case, with no scheme or port (spec section 6,
# "Team RP IDs"), the domain whose /.well-known/webauthn lists the related origins.
_RP_ID = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")


def _check_rp_id(rp_id: str) -> str:
    if len(rp_id) > 253 or _RP_ID.fullmatch(rp_id) is None:
        raise PydanticCustomError(
            "rp_id", "must be a lowercase domain name with at least two labels, no scheme or port"
        )
    return rp_id


Repo = Annotated[str, AfterValidator(_check_repo)]
Origin = Annotated[str, AfterValidator(_check_origin)]
RpId = Annotated[str, AfterValidator(_check_rp_id)]
Tool = Annotated[str, AfterValidator(_check_tool)]
Scope = Annotated[str, AfterValidator(_check_scope)]


# --------------------------------------------------------------------------
# Rules (spec section 8, "Rules")
# --------------------------------------------------------------------------


def _text(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and value != ""


def _one_of(*allowed: object) -> Callable[[Any], bool]:
    def check(value: Any) -> bool:
        return isinstance(value, str) and value in allowed

    return check


def _patterns(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(_text(v) for v in value)


def _integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


_OPS = CATALOG.enums["rule.op"]
_LEVELS = tuple(str(level) for level in CATALOG.enums["analysis.level"])
# `new`, a level of `counts`, or `new.<level>`, that level of `new_counts` (decision 0104).
_METRICS = ("new", *_LEVELS, *(f"new.{level}" for level in _LEVELS))
_EVIDENCE_KINDS = CATALOG.enums["evidence.kind"]
# The fields of the known kinds (catalog `rules` and `rules_optional`): a check and what
# it requires.
RULE_FIELDS: Mapping[str, tuple[Callable[[Any], bool], str]] = {
    "from": (_text, "a non-empty string"),
    "to": (_text, "a non-empty string"),
    "via": (_text, "a non-empty string"),
    "order": (_patterns, "a non-empty list of non-empty strings"),
    "evidence_kind": (_one_of(*_EVIDENCE_KINDS), "one of " + ", ".join(map(str, _EVIDENCE_KINDS))),
    "result": (_text, "a non-empty string"),
    "source": (_text, "a non-empty string"),
    "metric": (_one_of(*_METRICS), "one of " + ", ".join(map(str, _METRICS))),
    "op": (_one_of(*_OPS), "one of " + ", ".join(map(str, _OPS))),
    "value": (_integer, "an integer"),
    "workflow": (_text, "a non-empty string"),
}


def rule_problem(rule: Any) -> str | None:
    """Why a rule is malformed, or None.

    A rule is an object with a `kind`, a non-empty string. A known kind (catalog
    `rules`) has each of its fields, and the optional ones it has (catalog
    `rules_optional`), of the type spec section 8 gives them; other fields are
    allowed. An unknown kind is not checked: gates that enforce it report it
    (`unknown_kind`), so a log written by a newer node stays valid.
    """
    if not isinstance(rule, Mapping):
        return "must be an object"
    kind = rule.get("kind")
    if not _text(kind):
        return "kind must be a non-empty string"
    for name in CATALOG.rules.get(kind, ()):
        if name not in rule:
            return f"{name} is missing"
        check, required = RULE_FIELDS[name]
        if not check(rule[name]):
            return f"{name} must be {required}"
    for name in CATALOG.rules_optional.get(kind, ()):
        check, required = RULE_FIELDS[name]
        if name in rule and not check(rule[name]):
            return f"{name} must be {required}"
    return None


def _check_rule(rule: Any) -> Any:
    problem = rule_problem(rule)
    if problem is not None:
        raise PydanticCustomError("rule", problem)
    return rule


# Any, so that every problem has the message of `rule_problem` (spec vectors).
Rule = Annotated[Any, AfterValidator(_check_rule)]


# --------------------------------------------------------------------------
# Task links and changes (spec section 6, "Tasks")
# --------------------------------------------------------------------------

# The fields a `task.updated` may change (decision 0107).
TASK_CHANGES = ("title", "implements")


def implements_problem(value: Any) -> str | None:
    """Why `implements` is malformed, or None: a sorted list of event ids, no repeats."""
    if not isinstance(value, list) or not all(is_event_id(v) for v in value):
        return "must be a list of event ids"
    if value != sorted(set(value)):
        return "must be sorted and without repeats"
    return None


def changes_problem(changes: Any) -> str | None:
    """Why a `task.updated.changes` is malformed, or None: a closed object with an
    optional `title` (a non-empty string) and an optional `implements`."""
    if not isinstance(changes, Mapping):
        return "must be an object"
    for name in sorted(changes):
        if name not in TASK_CHANGES:
            return f"unknown field {name}"
    if "title" in changes and not _text(changes["title"]):
        return "title must be a non-empty string"
    if "implements" in changes:
        problem = implements_problem(changes["implements"])
        if problem is not None:
            return f"implements {problem}"
    return None


def _checked(name: str, problem_of: Callable[[Any], str | None]) -> Callable[[Any], Any]:
    def check(value: Any) -> Any:
        problem = problem_of(value)
        if problem is not None:
            raise PydanticCustomError(name, problem)
        return value

    return check


# Any, so that every problem has the message of its check (spec vectors).
Implements = Annotated[Any, AfterValidator(_checked("implements", implements_problem))]
TaskChanges = Annotated[Any, AfterValidator(_checked("changes", changes_problem))]


# --------------------------------------------------------------------------
# Merges and reviews (spec section 6, "Merge time" and "Review evidence")
# --------------------------------------------------------------------------


def merged_at_problem(value: Any) -> str | None:
    """Why a merge's `merged_at` is malformed, or None: `YYYY-MM-DDTHH:MM:SSZ`."""
    return None if parse_utc(value) is not None else "must be a UTC time YYYY-MM-DDTHH:MM:SSZ"


def reviewer_problem(value: Any) -> str | None:
    return None if _text(value) else "must be a non-empty string"


def changed_files_problem(value: Any) -> str | None:
    """Why a merge's `changed_files` is malformed, or None: an integer of at least 0."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return None
    return "must be an integer of at least 0"


MergedAt = Annotated[Any, AfterValidator(_checked("merged_at", merged_at_problem))]
Reviewer = Annotated[Any, AfterValidator(_checked("reviewer", reviewer_problem))]
ChangedFiles = Annotated[Any, AfterValidator(_checked("changed_files", changed_files_problem))]


# --------------------------------------------------------------------------
# Organizations and projects (spec section 6, "Organizations and projects")
# --------------------------------------------------------------------------


def organization_problem(value: Any) -> str | None:
    """Why an organization id is malformed, or None: `org_` and a slug (catalog
    `organization_pattern`)."""
    if CATALOG.is_organization_id(value):
        return None
    return "must be org_ followed by lowercase letters, digits, _ or -"


def event_id_problem(value: Any) -> str | None:
    return None if is_event_id(value) else "must be an event id"


# A return's `returns_to` (spec section 6, "Returns"), with the vectors' message.
ReturnsTo = Annotated[Any, AfterValidator(_checked("returns_to", event_id_problem))]


def repos_problem(value: Any) -> str | None:
    """Why a project's `repos` are malformed, or None: a non-empty sorted list of repos
    without repeats, each of the form of spec section 7."""
    if not isinstance(value, list) or not value or not all(_text(r) for r in value):
        return "must be a non-empty list of repos"
    if value != sorted(set(value)):
        return "must be sorted and without repeats"
    for repo in value:
        try:
            _check_repo(repo)
        except ValueError as exc:
            return str(exc)
    return None


def replicates_problem(value: Any) -> str | None:
    """Why `replicates` is malformed, or None: exactly an `organization` and the `event`
    of its log that the event copies."""
    if not isinstance(value, Mapping) or sorted(value) != ["event", "organization"]:
        return "must be an object with exactly organization and event"
    problem = organization_problem(value["organization"])
    if problem is not None:
        return "organization " + problem
    problem = event_id_problem(value["event"])
    return None if problem is None else "event " + problem


# Any, so that every problem has the message of its check (spec vectors).
OrganizationId = Annotated[Any, AfterValidator(_checked("organization", organization_problem))]
ProjectEvent = Annotated[Any, AfterValidator(_checked("project_event", event_id_problem))]
ProjectRepos = Annotated[Any, AfterValidator(_checked("repos", repos_problem))]
Replicates = Annotated[Any, AfterValidator(_checked("replicates", replicates_problem))]


# --------------------------------------------------------------------------
# Queues (spec section 6, "Queues")
# --------------------------------------------------------------------------


def queue_tasks_problem(value: Any) -> str | None:
    """Why the `tasks` of a queue event are malformed, or None: event ids, no repeats."""
    if not isinstance(value, list) or not all(is_event_id(v) for v in value):
        return "must be a list of event ids"
    if len(set(value)) != len(value):
        return "must be without repeats"
    return None


def basis_problem(basis: Any) -> str | None:
    """Why a `queue.proposed.basis` is malformed, or None: an object with `algorithm`, a
    non-empty string, and `events`, a non-empty sorted list of event ids without
    repeats; other fields are allowed."""
    if not isinstance(basis, Mapping):
        return "must be an object"
    if not _text(basis.get("algorithm")):
        return "algorithm must be a non-empty string"
    events = basis.get("events")
    if not isinstance(events, list) or not events or not all(is_event_id(v) for v in events):
        return "events must be a non-empty list of event ids"
    if events != sorted(set(events)):
        return "events must be sorted and without repeats"
    return None


QueueTasks = Annotated[Any, AfterValidator(_checked("tasks", queue_tasks_problem))]
QueueBasis = Annotated[Any, AfterValidator(_checked("basis", basis_problem))]


# --------------------------------------------------------------------------
# Lists of proposals (spec section 6, "Lists of proposals")
# --------------------------------------------------------------------------


def proposals_problem(value: Any) -> str | None:
    """Why the `proposals` of a confirmation or a dismissal are malformed, or None: event
    ids, sorted, without repeats, PROPOSALS_MIN to PROPOSALS_MAX of them."""
    if not isinstance(value, list) or not all(is_event_id(v) for v in value):
        return "must be a list of event ids"
    if value != sorted(set(value)):
        return "must be sorted and without repeats"
    if not PROPOSALS_MIN <= len(value) <= PROPOSALS_MAX:
        return f"must hold {PROPOSALS_MIN} to {PROPOSALS_MAX} event ids"
    return None


def one_of_problem(type_: str, data: Mapping[str, Any]) -> tuple[str, str, bool] | None:
    """(field, problem, missing) when `data` does not carry exactly one field of each of
    the type's catalog `one_of` groups (spec section 8, step 3), or None. A group with
    no field is `missing` its first field, as the structural check reports it."""
    spec = CATALOG.type_spec(type_)
    for group in spec.one_of if spec is not None else ():
        present = [name for name in group if name in data]
        if not present:
            return group[0], f"one of {', '.join(group)} is required", True
        if len(present) > 1:
            return present[0], f"only one of {', '.join(group)}", False
    return None


Proposals = Annotated[Any, AfterValidator(_checked("proposals", proposals_problem))]


def listed_proposals(data: Mapping[str, Any]) -> list[Any]:
    """What a `dependency.confirmed` or `proposal.dismissed` acts on: its list
    `proposals`, or its one `proposal` (spec section 6, "Lists of proposals")."""
    proposals = data.get("proposals")
    return list(proposals) if isinstance(proposals, list) else [data.get("proposal")]


class _OneOf(BaseModel):
    """A payload of a type with catalog `one_of` groups: exactly one field of each."""

    model_config = ConfigDict(strict=True, frozen=True, extra="allow", populate_by_name=True)
    TYPE: ClassVar[str]

    @model_validator(mode="after")
    def _exactly_one(self) -> _OneOf:
        given = {name: True for name in type(self).model_fields if getattr(self, name) is not None}
        found = one_of_problem(self.TYPE, given)
        if found is not None:
            field, problem, _ = found
            raise PydanticCustomError("one_of", f"{field}: {problem}")
        return self


def _check_sorted(ids: list[str]) -> list[str]:
    if ids != sorted(set(ids)):
        raise PydanticCustomError("sorted", "must be sorted and distinct")
    return ids


SortedIds = Annotated[list[EventId], AfterValidator(_check_sorted)]


# --------------------------------------------------------------------------
# Optional anchor fields (spec section 7)
# --------------------------------------------------------------------------


def _line(value: Any) -> bool:
    return _integer(value) and value >= 1


# The optional fields of anchors (catalog `anchors_optional`): a check and what it
# requires.
ANCHOR_FIELDS: Mapping[str, tuple[Callable[[Any], bool], str]] = {
    "line": (_line, "an integer of at least 1"),
}
# The `data` fields that hold anchors: `anchors`, and an evidence's `refs`.
ANCHOR_LISTS = ("anchors", "refs")


def anchor_problem(data: Mapping[str, Any]) -> str | None:
    """`where: problem` for an anchor whose optional field has the wrong type, or None.

    `line`, optional on `file` and `symbol` anchors, is a 1-based line number. The
    models accept it as an extra field; this check gives every problem a message of
    its own (spec vectors).
    """
    for name in ANCHOR_LISTS:
        found = data.get(name)
        if not isinstance(found, list):
            continue
        for n, anchor in enumerate(found):
            kind = anchor.get("kind") if isinstance(anchor, Mapping) else None
            if not isinstance(kind, str):
                continue
            for field_name in CATALOG.anchors_optional.get(kind, ()):
                check, required = ANCHOR_FIELDS[field_name]
                if field_name in anchor and not check(anchor[field_name]):
                    return f"{name}.{n}: {field_name} must be {required}"
    return None


class _Model(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="allow", populate_by_name=True)


class _Closed(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")


# --------------------------------------------------------------------------
# Envelope
# --------------------------------------------------------------------------


class PersonActor(_Closed):
    kind: Literal["person"]
    person: Text


class AgentActor(_Closed):
    kind: Literal["agent"]
    person: Text
    tool: Tool
    role: Text | None = None


class SystemActor(_Closed):
    kind: Literal["system"]
    node: Text
    source: Text


Actor = Annotated[PersonActor | AgentActor | SystemActor, Field(discriminator="kind")]


class Clock(_Closed):
    ms: NonNegative
    c: NonNegative
    node: Text


class Content(_Closed):
    hash: Text
    cipher: Text
    key_scope: Text


class Signature(_Closed):
    scheme: Literal["ed25519", "webauthn-es256", "webauthn-es256-batch"]
    key: Text
    value: Text
    authenticator: Text | None = None
    client: Text | None = None
    batch: list[EventId] | None = None


class Envelope(_Closed):
    format: Literal["agatha/v0"]
    id: EventId
    team: Text
    type: Text
    actor: Actor
    clock: Clock
    parents: list[EventId]
    data: dict[str, Any]
    content: Content | None = None
    signature: Signature

    @model_validator(mode="after")
    def _batch(self) -> Envelope:
        """`signature.batch` exactly with the batch scheme, holding the event's id (spec
        section 3, "Batch signatures")."""
        batch, batched = self.signature.batch, self.signature.scheme == "webauthn-es256-batch"
        if batch is None:
            if batched:
                raise PydanticCustomError(
                    "batch", "signature.batch: required with webauthn-es256-batch"
                )
            return self
        if not batched:
            raise PydanticCustomError("batch", "signature.batch: only with webauthn-es256-batch")
        problem = batch_problem(batch, self.id)
        if problem is not None:
            raise PydanticCustomError("batch", f"signature.batch: {problem}")
        return self


# --------------------------------------------------------------------------
# Anchors (spec section 7)
# --------------------------------------------------------------------------


class RepoAnchor(_Model):
    kind: Literal["repo"]
    repo: Repo


class CommitAnchor(_Model):
    kind: Literal["commit"]
    repo: Repo
    sha: Text


class PrAnchor(_Model):
    kind: Literal["pr"]
    repo: Repo
    number: NonNegative


class FileAnchor(_Model):
    """`line` (optional): checked by `anchor_problem`."""

    kind: Literal["file"]
    repo: Repo
    path: Text
    commit: Text


class SymbolAnchor(_Model):
    """`line` (optional): checked by `anchor_problem`."""

    kind: Literal["symbol"]
    repo: Repo
    symbol: Text
    commit: Text


class TrackerAnchor(_Model):
    kind: Literal["tracker"]
    system: Text
    type: Text
    id: Text | int


class CiAnchor(_Model):
    kind: Literal["ci"]
    provider: Text
    run: Text | int


class TaskAnchor(_Model):
    kind: Literal["task"]
    task: EventId


Anchor = Annotated[
    RepoAnchor
    | CommitAnchor
    | PrAnchor
    | FileAnchor
    | SymbolAnchor
    | TrackerAnchor
    | CiAnchor
    | TaskAnchor,
    Field(discriminator="kind"),
]

# --------------------------------------------------------------------------
# Payloads, one per catalog type
# --------------------------------------------------------------------------


class InitialKey(_Model):
    key: Text
    public_key: Text


class OrganizationCreated(_Model):
    name: Text
    webauthn_origins: Annotated[list[Text], Field(min_length=1)]
    initial_key: InitialKey


class TeamCreated(OrganizationCreated):
    organization: OrganizationId = None
    project_event: ProjectEvent = None


class TeamOriginAdded(_Model):
    origin: Origin


class TeamRpIdAdded(_Model):
    rp_id: RpId


class TeamOrganizationSet(_Model):
    organization: OrganizationId
    project_event: ProjectEvent


class RepoChange(_Model):
    repo: Repo


class ProjectCreated(_Model):
    project: Text
    name: Text
    repos: ProjectRepos
    log: Text


class ProjectRepoChange(_Model):
    project: Text
    repo: Repo


class ProjectArchived(_Model):
    project: Text


class _Replicable(_Model):
    replicates: Replicates = None


class PersonAdded(_Replicable):
    person: Text
    name: Text


class KeyRegistered(_Replicable):
    key: Text
    key_class: Literal["presence", "node", "encryption"]
    person: Text
    public_key: Text
    node: Text | None = None


class KeyRevoked(_Replicable):
    key: Text


class RoleChange(_Replicable):
    person: Text
    role: RoleName
    scope: Scope


class InitiativeCreated(_Model):
    title: Text
    repos: list[Repo]
    priority: int | str


class InitiativeUpdated(_Model):
    initiative: EventId
    changes: dict[str, Any]


class InitiativeCancelled(_Model):
    initiative: EventId


class TaskCreated(_Model):
    """`implements`: the decisions the task applies (spec section 6, "Tasks")."""

    initiative: EventId
    title: Text
    implements: Implements | None = None


class TaskProposed(TaskCreated):
    """`anchors`: a connector's proposal names its tracker item (spec section 9, "Tasks")."""

    anchors: list[Anchor] | None = None


class TaskUpdated(_Model):
    """`changes` holds the fields it sets; its brief is its separable content."""

    task: EventId
    changes: TaskChanges
    anchors: list[Anchor] | None = None


class TaskCancelled(_Model):
    task: EventId


class DependencyProposed(_Model):
    from_: EventId = Field(alias="from")
    to: EventId
    origin: Literal["declared", "code"]
    anchors: list[Anchor]


class DependencyConfirmed(_OneOf):
    """One dependency proposal, or a list of them (spec section 6, "Lists of proposals")."""

    TYPE: ClassVar[str] = "dependency.confirmed"
    proposal: EventId | None = None
    proposals: Proposals | None = None


class DependencyWithdrawn(_Model):
    dependency: EventId


class QueueProposed(_Model):
    """`tasks` in the proposed order; `basis` what it was computed from (spec section 6)."""

    person: Text
    tasks: QueueTasks
    basis: QueueBasis


class QueueConfirmed(_Model):
    proposal: EventId
    tasks: QueueTasks


class ProposalDismissed(_OneOf):
    """Task, dependency or queue proposals out of the inbox (spec section 6, "Dismissals"):
    one, or a list of them ("Lists of proposals")."""

    TYPE: ClassVar[str] = "proposal.dismissed"
    proposal: EventId | None = None
    proposals: Proposals | None = None


class SessionStarted(_Model):
    task: EventId
    trace_level: TraceLevel


class SessionEnded(_Model):
    session: EventId


class AttemptRecorded(_Model):
    session: EventId
    result: Literal["accepted", "discarded"]
    anchors: list[Anchor]


class StepRecorded(_Model):
    session: EventId
    anchors: list[Anchor]


class DeliveryObserved(_Model):
    kind: Literal["commit", "pr_opened", "pr_merged", "pr_closed", "deployment"]
    repo: Repo
    ref: int | Text
    anchors: list[Anchor]
    task: EventId | None = None
    session: EventId | None = None
    sessions: list[EventId] | None = None
    merge_commit: Text | None = None
    merged_at: MergedAt | None = None
    changed_files: ChangedFiles | None = None


class AnalysisCounts(_Closed):
    """Results of an analysis by SARIF level (spec section 6, "Analysis evidence")."""

    error: NonNegative
    warning: NonNegative
    note: NonNegative
    none: NonNegative


class EvidenceRecorded(_Model):
    """`workflow`: the CI workflow that ran. `source`, `counts`, `new` and `new_counts`:
    an analysis. `reviewer`: who submitted a review on a forge (spec section 6)."""

    kind: Literal["tests", "review", "ci", "analysis", "manual"]
    result: Text
    refs: list[Anchor | EventId]
    task: EventId | None = None
    session: EventId | None = None
    repo: Repo | None = None
    ref: int | Text | None = None
    workflow: Text | None = None
    source: Text | None = None
    counts: AnalysisCounts | None = None
    new: NonNegative | None = None
    new_counts: AnalysisCounts | None = None
    reviewer: Reviewer | None = None


class DecisionProposed(_Model):
    """A decision's rule is `rule`, the same whatever the choice, or the `rule` of the
    alternative chosen (an alternative given as an object); never both (decision 0097).
    A return names in `returns_to` the decision it goes back to (spec section 6,
    "Returns")."""

    subject: Text
    alternatives: Annotated[list[Any], Field(min_length=1)]
    recommended: int | str
    scope: Scope
    anchors: list[Anchor]
    rule: Rule | None = None
    returns_to: ReturnsTo | None = None

    @model_validator(mode="after")
    def _alternative_rules(self) -> DecisionProposed:
        for n, alternative in enumerate(self.alternatives):
            if not isinstance(alternative, Mapping) or "rule" not in alternative:
                continue
            if self.rule is not None:
                raise PydanticCustomError(
                    "rule",
                    f"alternatives.{n}.rule: not with data.rule, the rule of every alternative",
                )
            problem = rule_problem(alternative["rule"])
            if problem is not None:
                raise PydanticCustomError("rule", f"alternatives.{n}.rule: {problem}")
        return self


class DecisionSigned(_Model):
    proposal: EventId
    choice: int | str


class DecisionRejected(_Model):
    proposal: EventId


class DecisionSuperseded(_Model):
    original: EventId
    by: EventId


class RuleDefined(_Model):
    rule: Rule
    scope: Scope


class RuleRetired(_Model):
    rule: EventId


class GateConfigured(_Model):
    point: Literal["merge", "close", "deploy"]
    rules: list[EventId]
    strict: bool
    evaluators: list[Text] | None = None
    replaces: EventId | None = None


class Violation(_Model):
    """A rule a `gate.evaluated` found broken; other fields by kind (spec appendix A)."""

    rule: EventId


class GateEvaluated(_Model):
    """`base`: the merge base a `merge` gate compared the head with. `evidence`: the
    evidence its evidence rules read (spec section 8, "Gate evaluations"; decision 0100)."""

    gate: EventId
    target: EventId | PrAnchor
    commit: Text
    scanner_version: Text
    index_hash: Text
    rule_versions: SortedIds
    result: Text
    violations: list[Violation]
    base: Text | None = None
    evidence: SortedIds | None = None


class TraceLevelChanged(_Model):
    scope: Scope
    level: TraceLevel


class ContentSuppressed(_Model):
    key_scope: Text


class SignalRaised(_Model):
    severity: int
    reason: Text
    anchors: list[Anchor]
    scope: Scope | None = None
    evaluations: list[EventId] | None = None


class SignalHandled(_Model):
    signal: EventId
    action: Text


PAYLOADS: Mapping[str, type[BaseModel]] = {
    "team.created": TeamCreated,
    "team.origin_added": TeamOriginAdded,
    "team.rp_id_added": TeamRpIdAdded,
    "team.organization_set": TeamOrganizationSet,
    "repo.linked": RepoChange,
    "repo.unlinked": RepoChange,
    "organization.created": OrganizationCreated,
    "project.created": ProjectCreated,
    "project.repo_added": ProjectRepoChange,
    "project.repo_removed": ProjectRepoChange,
    "project.archived": ProjectArchived,
    "person.added": PersonAdded,
    "key.registered": KeyRegistered,
    "key.revoked": KeyRevoked,
    "role.granted": RoleChange,
    "role.revoked": RoleChange,
    "initiative.created": InitiativeCreated,
    "initiative.updated": InitiativeUpdated,
    "initiative.cancelled": InitiativeCancelled,
    "task.created": TaskCreated,
    "task.proposed": TaskProposed,
    "task.updated": TaskUpdated,
    "task.cancelled": TaskCancelled,
    "dependency.proposed": DependencyProposed,
    "dependency.confirmed": DependencyConfirmed,
    "dependency.withdrawn": DependencyWithdrawn,
    "queue.proposed": QueueProposed,
    "queue.confirmed": QueueConfirmed,
    "proposal.dismissed": ProposalDismissed,
    "session.started": SessionStarted,
    "session.ended": SessionEnded,
    "attempt.recorded": AttemptRecorded,
    "step.recorded": StepRecorded,
    "delivery.observed": DeliveryObserved,
    "evidence.recorded": EvidenceRecorded,
    "decision.proposed": DecisionProposed,
    "decision.signed": DecisionSigned,
    "decision.rejected": DecisionRejected,
    "decision.superseded": DecisionSuperseded,
    "rule.defined": RuleDefined,
    "rule.retired": RuleRetired,
    "gate.configured": GateConfigured,
    "gate.evaluated": GateEvaluated,
    "trace_level.changed": TraceLevelChanged,
    "content.suppressed": ContentSuppressed,
    "signal.raised": SignalRaised,
    "signal.handled": SignalHandled,
}


def describe(error: ValidationError) -> str:
    """First validation error as `loc: message`, stable across runs."""
    first = error.errors(include_url=False)[0]
    loc = ".".join(str(part) for part in first["loc"])
    return f"{loc}: {first['msg']}" if loc else str(first["msg"])


def parse_envelope(event: Mapping[str, Any]) -> Envelope:
    """Validate the envelope. Raises ValidationError."""
    return Envelope.model_validate(dict(event))


def parse_data(type_: str, data: Mapping[str, Any]) -> BaseModel:
    """Validate a payload against its type's model. Raises KeyError or ValidationError."""
    return PAYLOADS[type_].model_validate(dict(data))
