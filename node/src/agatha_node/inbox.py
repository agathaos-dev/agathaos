"""A person's inbox as the node serves it, and the drafts that act on its items.

Items, recipients and order are computed by core's projection (State `inbox`,
decision 0038); the node keeps the items addressed to one person and attaches
documents from the same State. The web page acts on an item by asking the node
for a person draft (decision 0054), which the person signs on the Sign page
with a passkey like any draft the CLI makes (decision 0036). The checks here
only read the State: the item is open in the person's inbox, and one unsigned
draft acts on an item at a time. A decision in force is not an inbox item: the
Decision view supersedes it, when core says the person may (decision 0058),
with a new decision (decision 0064): one core says may replace it, or a
proposal the person drafts just before (`decision.proposed`, which acts on no
item). A task is not one either: the Task view cancels it, likewise (decision
0060), and updates its title, the decisions it implements and its brief; an
initiative's page updates its brief (decision 0121).

A conflict item shows the events in conflict, read from the store, and the
person event types that resolve it, from core (`conflict_actions`): a
supersession of the conflicted decision, or a confirmation of the queue that
has both confirmations in its history (decision 0062).

A task, dependency or queue proposal shows what the person may sign on it, from
core (`proposal_actions`, decision 0118): accept or dismiss a task proposal;
confirm or dismiss a dependency, and withdraw a confirmed one (from the CLI, as
it is no longer an inbox item); confirm a queue proposal with its tasks
reordered (the inbox, or the Board's drag) or dismiss it. Core folds the open
dependency proposals of one initiative and one proposer into one item, acted on
with lists of proposals: one draft confirms or dismisses up to `LIST_MAX` of them
(decision record 0199).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from agatha_core.ids import PROPOSALS_MAX
from agatha_core.models import listed_proposals
from agatha_core.projection import conflict_actions, decision_actions, replacement_candidates
from agatha_core.proposals import DISMISS, LISTS, list_actions, proposal_actions, proposal_kind
from agatha_core.store import LogStore
from agatha_core.task_view import initiative_actions, task_actions, team_actions

from agatha_node import drafts
from agatha_node.config import ConfigError
from agatha_node.repos import check_slug

# Inbox item kind -> the State collection holding its subject.
ENTITIES = {
    "signal": "signals",
    "decision": "decisions",
    "queue_proposal": "queue_proposals",
    "dependency_proposal": "dependencies",
    "task_proposal": "task_proposals",
}

# Person event type -> (data field naming the item, kind of the item it acts on).
ACTIONS = {
    "decision.signed": ("proposal", "decision"),
    "decision.rejected": ("proposal", "decision"),
    "signal.handled": ("signal", "signal"),
    "task.created": ("proposal", "task_proposal"),
    "dependency.confirmed": ("proposal", "dependency_proposal"),
}
# Drafted on a confirmed dependency (no longer an inbox item), when core says so.
WITHDRAW = "dependency.withdrawn"
# Proposal kind (core's `proposal_kind`) -> the kind of the target a draft on it acts on.
PROPOSALS = {
    "task_proposal": "task_proposal",
    "dependency": "dependency_proposal",
    "queue_proposal": "queue",
}
# Drafted from the Decision view on a decision in force, or on a conflicted one
# from its conflict item; `by` names the decision that replaces it.
SUPERSEDE = "decision.superseded"
# Drafted from the Decision view as the new decision of a supersession; acts on no item.
PROPOSE = "decision.proposed"
# Drafted on a queue proposal or a queue conflict: names a queue proposal, acts on its
# person's queue (one draft per queue at a time).
CONFIRM = "queue.confirmed"
# Drafted from the Task view (decision 0060), when core says the person may.
CANCEL = "task.cancelled"
# Drafted from the Task view and an initiative's page (decision 0121), when core says
# the person may; the brief goes in the draft's content.
UPDATE = "task.updated"
UPDATE_INITIATIVE = "initiative.updated"
UPDATES = (UPDATE, UPDATE_INITIATIVE)
# Drafted from the Board and an initiative's page (W1), when core says the person may:
# a task with no proposal (its brief in the draft's content), and an initiative.
CREATE_TASK = "task.created"
CREATE_INITIATIVE = "initiative.created"
# Conflict kind -> kind of the target its resolution acts on (the subject is the same).
RESOLVES = {"decision_concurrent": "decision", "queue_concurrent": "queue"}
# The open dependency proposals of one initiative and one proposer, folded by core into
# one item; a list draft (`proposals`) acts on each proposal it names (decision e0e7a851).
GROUP = "dependency_proposals"
# Proposals one list draft names: the spec's bound (section 6, "Lists of proposals").
LIST_MAX = PROPOSALS_MAX


class ActionRefused(Exception):
    """The inbox cannot draft this event; `status` is the HTTP status to answer."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def items_of(doc: Mapping[str, Any], person: str) -> list[dict[str, Any]]:
    """The projection's inbox items addressed to `person`, in the projection's order.

    A conflict item adds what `person` may sign to resolve it (`actions`) and,
    for a decision conflict, the decision (`entity`); a proposal what `person` may
    sign on it (`actions`) and the titles of the tasks it names (`task_titles`).
    """
    items = []
    for item in doc["inbox"]:
        if person not in item["to"]:
            continue
        out = dict(item)
        out["evidence"] = [{"id": e, **doc["evidence"][e]} for e in item["evidence"]]
        collection = ENTITIES.get(item["kind"])
        if item.get("conflict") == "decision_concurrent":
            collection = "decisions"
        if collection is not None:
            out["entity"] = doc[collection][item["subject"]]
        if item["kind"] == "conflict":
            out["actions"] = conflict_actions(doc, item, person)
        elif item["kind"] == GROUP:
            # What the person may sign on all of them at once, as lists (decision e0e7a851).
            out["actions"] = list_actions(doc, item["proposals"], person)
            out["entities"] = {p: doc["dependencies"][p] for p in item["proposals"]}
            named = [e[end] for e in out["entities"].values() for end in ("from", "to")]
            out["task_titles"] = {t: doc["tasks"][t]["title"] for t in named if t in doc["tasks"]}
        elif proposal_kind(doc, item["subject"]) is not None:
            out["actions"] = proposal_actions(doc, item["subject"], person)
            named = [
                *out["entity"].get("tasks", ()),
                *(out["entity"].get(k) for k in ("from", "to")),
            ]
            out["task_titles"] = {
                t: doc["tasks"][t]["title"]
                for t in named
                if isinstance(t, str) and t in doc["tasks"]
            }
        initiative = doc["initiatives"].get(item["scope"])
        if initiative is not None:
            out["scope_title"] = initiative.get("title")
        items.append(out)
    return items


def with_events(items: list[dict[str, Any]], store: LogStore, doc: Mapping[str, Any]) -> None:
    """Add to each conflict item its events as recorded (`conflict_events`), in order.

    Each is `{id, type, actor, ms, data}`; one that lists tasks adds their titles,
    a gate evaluation the key that signed it.
    """
    for item in items:
        if item["kind"] != "conflict":
            continue
        shown = []
        for event_id in item["events"]:
            stored = store.get(event_id)
            assert stored is not None and stored.event is not None
            event = stored.event
            entry: dict[str, Any] = {
                "id": event_id,
                "type": event["type"],
                "actor": event["actor"],
                "ms": event["clock"]["ms"],
                "data": event["data"],
            }
            if event["type"] == "gate.evaluated":
                entry["key"] = event["signature"]["key"]  # trusted if the gate lists it
            tasks = event["data"].get("tasks")
            if isinstance(tasks, list):
                entry["titles"] = {t: doc["tasks"][t]["title"] for t in tasks if t in doc["tasks"]}
            shown.append(entry)
        item["conflict_events"] = shown


def item_target(item: Mapping[str, Any]) -> tuple[str, str]:
    """(kind, subject) that drafts acting on an inbox item name; see `acts_on`. A queue
    proposal's drafts act on its person's queue, like those resolving a queue conflict."""
    if item["kind"] == "queue_proposal":
        return "queue", str(item["person"])
    kind = RESOLVES.get(item.get("conflict", ""), item["kind"])
    return kind, item["subject"]


def _target(type_: str, data: Mapping[str, Any], doc: Mapping[str, Any]) -> tuple[str, str] | None:
    """(data field naming the subject, kind of the subject) of an action type; a
    dismissal's kind is that of the proposal it names."""
    if type_ == SUPERSEDE:
        return ("original", "decision")
    if type_ == CONFIRM:
        return ("proposal", "queue")
    if type_ in (CANCEL, UPDATE):
        return ("task", "task")
    if type_ == UPDATE_INITIATIVE:
        return ("initiative", "initiative")
    if type_ == WITHDRAW:
        return ("dependency", "dependency_proposal")
    if type_ == DISMISS:
        kind = proposal_kind(doc, data.get("proposal"))
        return ("proposal", PROPOSALS[kind]) if kind is not None else ("proposal", "proposal")
    return ACTIONS.get(type_)


def _subject(kind: str, named: Any, doc: Mapping[str, Any]) -> str | None:
    """The subject a draft acts on: what it names, or the person of a queue proposal."""
    if not isinstance(named, str):
        return None
    if kind != "queue":
        return named
    proposal = doc["queue_proposals"].get(named)
    return str(proposal["person"]) if proposal is not None else None


def list_data(doc: Mapping[str, Any], dependencies: Iterable[str]) -> list[dict[str, Any]]:
    """The `data` of the drafts that act on `dependencies`: one per initiative of their
    `from` tasks, in the order initiatives were created, and per `LIST_MAX` of its
    dependencies, sorted; `proposals` lists them, or `proposal` names one alone."""
    by_initiative: dict[str, set[str]] = {}
    for dependency in dependencies:
        scope = doc["tasks"][doc["dependencies"][dependency]["from"]]["initiative"]
        by_initiative.setdefault(scope, set()).add(dependency)
    out: list[dict[str, Any]] = []
    for scope in sorted(by_initiative, key=list(doc["initiatives"]).index):
        ids = sorted(by_initiative[scope])
        for start in range(0, len(ids), LIST_MAX):
            chunk = ids[start : start + LIST_MAX]
            out.append({"proposals": chunk} if len(chunk) > 1 else {"proposal": chunk[0]})
    return out


def _listed_target(type_: str, proposal: Any, doc: Mapping[str, Any]) -> tuple[str, str] | None:
    """(kind, subject) of one proposal a list draft names: a confirmation acts on a
    dependency proposal, a dismissal on a proposal of its kind."""
    kind = "dependency_proposal"
    if type_ == DISMISS:
        found = proposal_kind(doc, proposal)
        kind = PROPOSALS[found] if found is not None else "proposal"
    subject = _subject(kind, proposal, doc)
    return (kind, subject) if subject is not None else None


def targets_of(draft: drafts.Draft, doc: Mapping[str, Any]) -> list[tuple[str, str]]:
    """(kind, subject) of each inbox item, decision, queue or task a draft acts on: one,
    or each proposal of a list (`proposals`, decision e0e7a851)."""
    type_, data = draft.body["type"], draft.body["data"]
    if type_ in LISTS and isinstance(data.get("proposals"), list):
        found = (_listed_target(type_, p, doc) for p in listed_proposals(data))
        return [t for t in found if t is not None]
    action = _target(type_, data, doc)
    if action is None:
        return []
    field, kind = action
    subject = _subject(kind, data.get(field), doc)
    return [(kind, subject)] if subject is not None else []


def acts_on(draft: drafts.Draft, doc: Mapping[str, Any]) -> tuple[str, str] | None:
    """(kind, subject) of the inbox item, decision, queue or task a draft acts on (the
    first, for a list of proposals), or None."""
    return next(iter(targets_of(draft, doc)), None)


def with_drafts(
    items: list[dict[str, Any]], waiting: Iterable[drafts.Draft], doc: Mapping[str, Any]
) -> None:
    """Add to each item the unsigned drafts that act on it (`drafts`); a folded group of
    dependency proposals, those that act on any of them."""
    by_item: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for draft in waiting:
        for target in targets_of(draft, doc):
            by_item.setdefault(target, []).append(
                {"id": draft.id, "short": draft.short, "type": draft.body["type"]}
            )
    for item in items:
        if item["kind"] != GROUP:
            item["drafts"] = by_item.get(item_target(item), [])
            continue
        shown: dict[Any, dict[str, Any]] = {}
        for proposal in item["proposals"]:
            for acting in by_item.get(("dependency_proposal", proposal), []):
                shown.setdefault(acting["id"], acting)
        item["drafts"] = list(shown.values())


def _check_replacement(
    doc: Mapping[str, Any],
    person: str,
    original: str,
    by: str,
    waiting: Iterable[drafts.Draft],
) -> None:
    """`by` is a decision core says may replace `original`, or the person's unsigned proposal."""
    if by in replacement_candidates(doc, original):
        return
    if any(d.id == by and d.person == person and d.body["type"] == PROPOSE for d in waiting):
        return
    raise ActionRefused(
        409,
        f"{drafts.short_id(by)} cannot replace decision {drafts.short_id(original)}: it must be"
        " an open proposal or a decision in force, outside its chain, or your proposal draft",
    )


def check_supersession(
    doc: Mapping[str, Any],
    person: str,
    original: str,
    waiting: Iterable[drafts.Draft],
    by: str | None = None,
) -> None:
    """Refuse a supersession of `original` that `person` may not draft now.

    Core says whether the person may supersede it (`decision_actions`); `by`,
    when given, must be able to replace it; and one unsigned draft acts on a
    decision at a time. The CLI checks before it drafts the new proposal.
    """
    waiting = list(waiting)
    decision = doc["decisions"].get(original)
    if decision is None:
        raise ActionRefused(409, f"no decision {drafts.short_id(original)} in this team")
    if SUPERSEDE not in decision_actions(doc, original, person):
        raise ActionRefused(
            409,
            f"{person} cannot supersede decision {drafts.short_id(original)}"
            f" (it is {decision['state']})",
        )
    if by is not None:
        _check_replacement(doc, person, original, by, waiting)
    _check_free(doc, person, ("decision", original), waiting)


def _check_update(
    doc: Mapping[str, Any], person: str, task: str, changes: Mapping[str, Any]
) -> None:
    """A task `person` may update, read from core, implementing decisions of this team."""
    if task not in doc["tasks"]:
        raise ActionRefused(409, f"no task {drafts.short_id(task)} in this team")
    if UPDATE not in task_actions(doc, task, person):
        raise ActionRefused(409, f"{person} cannot update task {drafts.short_id(task)}")
    for decision in changes.get("implements", ()):
        if decision not in doc["decisions"]:
            raise ActionRefused(409, f"no decision {drafts.short_id(decision)} in this team")


def _check_initiative_update(
    doc: Mapping[str, Any],
    person: str,
    initiative: str,
    changes: Mapping[str, Any],
    waiting: Iterable[drafts.Draft],
) -> None:
    """An initiative `person` may update, read from core, or `person`'s unsigned
    `initiative.created` draft when core says they may create one (its brief, signed
    after it in the same batch); the web changes its brief only."""
    if initiative not in doc["initiatives"]:
        created = any(
            d.id == initiative and d.person == person and d.body["type"] == CREATE_INITIATIVE
            for d in waiting
        )
        if not created:
            raise ActionRefused(409, f"no initiative {drafts.short_id(initiative)} in this team")
        if CREATE_INITIATIVE not in team_actions(doc, person):
            raise ActionRefused(
                409, f"{person} cannot update initiative {drafts.short_id(initiative)}"
            )
    elif UPDATE_INITIATIVE not in initiative_actions(doc, initiative, person):
        state = doc["initiatives"][initiative]["state"]
        raise ActionRefused(
            409,
            f"{person} cannot update initiative {drafts.short_id(initiative)} (it is {state})",
        )
    if changes:
        raise ActionRefused(422, "the web changes an initiative's brief only: `changes` is {}")


def _check_creation(
    doc: Mapping[str, Any], person: str, type_: str, data: Mapping[str, Any]
) -> None:
    """A new initiative `person` may create in the team, or a new task (no proposal) in a
    signed initiative where `person` may create one, implementing decisions of this
    team; read from core."""
    if type_ == CREATE_INITIATIVE:
        if CREATE_INITIATIVE not in team_actions(doc, person):
            raise ActionRefused(409, f"{person} cannot create an initiative in this team")
        try:
            for repo in data["repos"]:
                check_slug(repo)
        except ConfigError as exc:
            raise ActionRefused(422, str(exc)) from exc
        return
    initiative = data["initiative"]
    if initiative not in doc["initiatives"]:
        raise ActionRefused(409, f"no initiative {drafts.short_id(initiative)} in this team")
    if CREATE_TASK not in initiative_actions(doc, initiative, person):
        state = doc["initiatives"][initiative]["state"]
        raise ActionRefused(
            409,
            f"{person} cannot create a task in initiative {drafts.short_id(initiative)}"
            f" (it is {state})",
        )
    for decision in data.get("implements", ()):
        if decision not in doc["decisions"]:
            raise ActionRefused(409, f"no decision {drafts.short_id(decision)} in this team")


def _check_free(
    doc: Mapping[str, Any], person: str, target: tuple[str, str], waiting: Iterable[drafts.Draft]
) -> None:
    for draft in waiting:
        if draft.person == person and target in targets_of(draft, doc):
            raise ActionRefused(
                409, f"draft {draft.short} already acts on this item: sign or discard it first"
            )


def _check_list(
    doc: Mapping[str, Any],
    person: str,
    type_: str,
    proposals: list[str],
    waiting: Iterable[drafts.Draft],
) -> None:
    """A list acts on every proposal it names or on none (spec section 9): each is a
    proposal of this team, core says `person` may sign `type_` on all of them
    (`list_actions`), and no unsigned draft of theirs acts on any of them yet."""
    for proposal in proposals:
        if proposal_kind(doc, proposal) is None:
            raise ActionRefused(409, f"no proposal {drafts.short_id(proposal)} in this team")
    if type_ not in list_actions(doc, proposals, person):
        refused = next(p for p in proposals if type_ not in proposal_actions(doc, p, person))
        raise ActionRefused(409, f"{person} cannot sign {type_} on {drafts.short_id(refused)} now")
    waiting = list(waiting)
    for proposal in proposals:
        target = _listed_target(type_, proposal, doc)
        if target is not None:
            _check_free(doc, person, target, waiting)


def check_action(
    doc: Mapping[str, Any],
    person: str,
    type_: str,
    data: Mapping[str, Any],
    waiting: Iterable[drafts.Draft],
) -> None:
    """Refuse a draft that is not the action of an open item of `person`'s inbox.

    A supersession acts on a decision `person` may supersede, read from core; a
    cancellation or an update acts on a task `person` may cancel or update, and an
    initiative update on an initiative `person` may update, read from core. A
    queue confirmation (with exactly the proposal's tasks, reordered), a
    dismissal, and a dependency's confirmation or withdrawal act on a proposal
    core says `person` may sign them on (`proposal_actions`). A new initiative, and a
    new task with no proposal, are created where core says `person` may (W1). A
    confirmation or a dismissal that lists `proposals` acts on each of them, all or none
    (decision e0e7a851).
    """
    if type_ in LISTS and "proposals" in data:
        try:
            drafts.check_person_draft(type_, data)
        except drafts.DraftError as exc:
            raise ActionRefused(422, str(exc)) from exc
        _check_list(doc, person, type_, list(data["proposals"]), waiting)
        return
    creation = type_ == CREATE_INITIATIVE or (type_ == CREATE_TASK and "proposal" not in data)
    action = None if creation else _target(type_, data, doc)
    if action is None and type_ != PROPOSE and not creation:
        types = [*ACTIONS, SUPERSEDE, CONFIRM, CANCEL, UPDATE, UPDATE_INITIATIVE, PROPOSE]
        allowed = ", ".join(sorted({*types, WITHDRAW, DISMISS, CREATE_INITIATIVE}))
        raise ActionRefused(403, f"the web drafts only {allowed}, not {type_}")
    try:
        drafts.check_person_draft(type_, data)
    except drafts.DraftError as exc:
        raise ActionRefused(422, str(exc)) from exc
    if type_ == PROPOSE and "returns_to" in data:
        # The return route words the plan and checks the roles (decision record 0196).
        raise ActionRefused(
            422, "a return to a decision is drafted with POST /api/t/{team}/decisions/{id}/return"
        )
    if creation:
        _check_creation(doc, person, type_, data)
        return
    if action is None:
        return  # a proposal: any person of the team may make one (catalog roles)
    field, kind = action
    named = data.get(field)
    if not isinstance(named, str):
        raise ActionRefused(422, f"{type_} from the inbox names its item in `{field}`")
    subject = _subject(kind, named, doc)
    if subject is None:
        raise ActionRefused(409, f"no queue proposal {drafts.short_id(named)} in this team")
    if type_ == SUPERSEDE:
        check_supersession(doc, person, subject, waiting, data["by"])
        return
    if type_ == CANCEL:
        task = doc["tasks"].get(subject)
        if task is None:
            raise ActionRefused(409, f"no task {drafts.short_id(subject)} in this team")
        if CANCEL not in task_actions(doc, subject, person):
            raise ActionRefused(
                409,
                f"{person} cannot cancel task {drafts.short_id(subject)} (it is {task['state']})",
            )
    elif type_ == UPDATE:
        _check_update(doc, person, subject, data["changes"])
    elif type_ == UPDATE_INITIATIVE:
        _check_initiative_update(doc, person, subject, data["changes"], waiting)
    elif type_ in (CONFIRM, DISMISS, WITHDRAW, "dependency.confirmed"):
        if proposal_kind(doc, named) is None:
            raise ActionRefused(409, f"no proposal {drafts.short_id(named)} in this team")
        if type_ not in proposal_actions(doc, named, person):
            raise ActionRefused(
                409, f"{person} cannot sign {type_} on {drafts.short_id(named)} now"
            )
        if type_ == CONFIRM:
            check_reorder(doc, named, data["tasks"])
    elif not any(item_target(i) == (kind, subject) for i in items_of(doc, person)):
        what = kind.replace("_", " ")
        raise ActionRefused(
            409, f"{what} {drafts.short_id(subject)} is not open in {person}'s inbox"
        )
    _check_free(doc, person, (kind, subject), waiting)


def check_reorder(doc: Mapping[str, Any], proposal: str, tasks: Any) -> None:
    """A queue confirmation lists exactly its proposal's tasks, in any order (SPEC
    section 9, "Queues"): refused here before the person signs an invalid event."""
    expected = doc["queue_proposals"][proposal]["tasks"]
    if not isinstance(tasks, list) or sorted(map(str, tasks)) != sorted(expected):
        raise ActionRefused(
            422, f"the order must list the tasks of proposal {drafts.short_id(proposal)}, each once"
        )
