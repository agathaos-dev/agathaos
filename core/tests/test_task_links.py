"""Task briefs, task updates and task -> decision links (spec sections 3, 6 and 9,
appendix A "Tasks"; decision 0107)."""

from typing import Any

import pytest
from agatha_core.models import describe, parse_data
from agatha_core.order import order
from agatha_core.projection import project
from pydantic import ValidationError
from testkit import log_builder

API = "github.com/org/api"
STORY = {"kind": "tracker", "system": "shortcut", "type": "story", "id": 123}
OTHER_STORY = {"kind": "tracker", "system": "shortcut", "type": "story", "id": 999}


def base() -> Any:
    log = log_builder.LogBuilder()
    log.create_team("p_luis")
    log.grant("p_luis", "p_luis", "decider")
    log.grant("p_luis", "p_luis", "dev")
    log.register_node_key("p_luis", "k_luis_mac")
    log.register_node_key("p_luis", "k_shortcut", node="n_shortcut")
    return log


def shortcut() -> dict[str, str]:
    return {"kind": "system", "node": "n_shortcut", "source": "shortcut"}


def content(name: str) -> dict[str, str]:
    digest = name.encode().hex().ljust(64, "0")[:64]
    return {"hash": "sha256:" + digest, "cipher": "aes-256-gcm", "key_scope": "ks_" + "b" * 32}


def shown(event: str, name: str, suppressed: bool = False) -> dict[str, Any]:
    """A `brief` or `content` as the State shows it."""
    c = content(name)
    out = {"hash": c["hash"], "key_scope": c["key_scope"], "suppressed": suppressed}
    return {"event": event, **out} if event else out


def initiative(log: Any, title: str = "Billing") -> str:
    event = log.emit(
        "initiative.created", log.person("p_luis"), {"title": title, "repos": [API], "priority": 1}
    )
    return str(event["id"])


def decision(log: Any, scope: str = "team", subject: str = "S") -> str:
    data = {"subject": subject, "alternatives": ["a", "b"], "recommended": 0, "scope": scope}
    event = log.emit("decision.proposed", log.agent("p_luis"), {**data, "anchors": []})
    return str(event["id"])


def emit_options(data: dict[str, Any]) -> dict[str, Any]:
    """The LogBuilder.emit options among a helper's keyword arguments."""
    return {k: data.pop(k) for k in ("content", "parents") if k in data}


def propose(log: Any, init: str, actor: dict[str, Any] | None = None, **data: Any) -> str:
    kw = emit_options(data)
    actor = actor or log.agent("p_luis")
    event = log.emit("task.proposed", actor, {"initiative": init, "title": "T", **data}, **kw)
    return str(event["id"])


def create(log: Any, init: str, who: str = "p_luis", **data: Any) -> str:
    kw = emit_options(data)
    event = log.emit(
        "task.created", log.person(who), {"initiative": init, "title": "T", **data}, **kw
    )
    return str(event["id"])


def update(log: Any, task: str, actor: dict[str, Any], changes: dict[str, Any], **kw: Any) -> str:
    data: dict[str, Any] = {"task": task, "changes": changes}
    if "anchors" in kw:
        data["anchors"] = kw.pop("anchors")
    return str(log.emit("task.updated", actor, data, **kw)["id"])


def state(log: Any, **kw: Any) -> dict[str, Any]:
    return project(log.events, **kw).as_dict()


def invalid(log: Any) -> dict[str, str]:
    return {e["event"]: e["reason"] for e in state(log)["invalid_by_authority"]}


# -- payloads ------------------------------------------------------------------------


EID = "sha256:" + "a" * 64
EID2 = "sha256:" + "b" * 64


def problem(type_: str, data: dict[str, Any]) -> str:
    with pytest.raises(ValidationError) as exc:
        parse_data(type_, data)
    return describe(exc.value)


@pytest.mark.parametrize("type_", ["task.proposed", "task.created"])
def test_implements_is_a_sorted_list_of_event_ids(type_: str) -> None:
    data = {"initiative": EID, "title": "T"}
    parse_data(type_, {**data, "implements": [EID, EID2]})
    parse_data(type_, {**data, "implements": []})
    unsorted = "implements: must be sorted and without repeats"
    assert problem(type_, {**data, "implements": [EID2, EID]}) == unsorted
    assert problem(type_, {**data, "implements": [EID, EID]}) == unsorted
    assert problem(type_, {**data, "implements": ["d_1"]}) == (
        "implements: must be a list of event ids"
    )


def test_task_proposal_anchors_are_typed() -> None:
    parse_data("task.proposed", {"initiative": EID, "title": "T", "anchors": [STORY]})
    with pytest.raises(ValidationError):
        parse_data("task.proposed", {"initiative": EID, "title": "T", "anchors": [{"kind": "x"}]})


def test_task_changes_are_closed() -> None:
    parse_data("task.updated", {"task": EID, "changes": {}})
    parse_data("task.updated", {"task": EID, "changes": {"title": "U", "implements": [EID]}})
    parse_data("task.updated", {"task": EID, "changes": {"implements": []}, "anchors": [STORY]})
    cases = {
        "changes: unknown field priority": {"priority": 1, "title": "U"},
        "changes: title must be a non-empty string": {"title": ""},
        "changes: implements must be sorted and without repeats": {"implements": [EID2, EID]},
        "changes: implements must be a list of event ids": {"implements": "x"},
        "changes: must be an object": [],
    }
    for message, changes in cases.items():
        assert problem("task.updated", {"task": EID, "changes": changes}) == message


# -- proposals from a tracker --------------------------------------------------------


def test_system_proposal_needs_a_tracker_anchor() -> None:
    log = base()
    init = initiative(log)
    tracked = propose(log, init, shortcut(), anchors=[STORY])
    untracked = propose(log, init, shortcut(), anchors=[{"kind": "repo", "repo": API}])
    bare = propose(log, init, shortcut())
    doc = state(log)
    assert invalid(log) == {untracked: "not_tracked", bare: "not_tracked"}
    assert doc["task_proposals"][tracked] == {
        "initiative": init,
        "title": "T",
        "proposed_by": {"node": "n_shortcut", "source": "shortcut"},
        "state": "proposed",
        "implements": [],
        "tracker": [STORY],
    }
    assert [i["subject"] for i in doc["inbox"] if i["kind"] == "task_proposal"] == [tracked]


def test_agent_proposal_keeps_its_fields() -> None:
    log = base()
    init = initiative(log)
    d = decision(log)
    proposal = propose(log, init, implements=[d], anchors=[STORY], content=content("brief"))
    assert state(log)["task_proposals"][proposal] == {
        "initiative": init,
        "title": "T",
        "proposed_by": {"person": "p_luis", "tool": "claude-code"},
        "state": "proposed",
        "implements": [d],
        "tracker": [STORY],
        "content": shown("", "brief"),
    }


def test_accepted_proposal_gives_the_task_its_links() -> None:
    log = base()
    init = initiative(log)
    d = decision(log)
    proposal = propose(log, init, shortcut(), anchors=[STORY], implements=[d])
    t = create(log, init, proposal=proposal)
    task = state(log)["tasks"][t]
    assert task["implements"] == [d]
    assert task["tracker"] == [STORY]
    assert "brief" not in task
    plain = create(log, init)
    task = state(log)["tasks"][plain]
    assert (task["implements"], task["tracker"]) == ([], [])


# -- implements ------------------------------------------------------------------------


def test_implements_names_decisions_in_causal_history() -> None:
    log = base()
    init = initiative(log)
    before = log.heads()
    concurrent = decision(log)
    known = decision(log)
    blind = create(log, init, implements=[concurrent], parents=before)
    not_a_decision = create(log, init, implements=[init])
    proposal = propose(log, init, implements=sorted([known, init]))
    t = create(log, init)
    bad_update = update(log, t, log.person("p_luis"), {"implements": [t]})
    assert invalid(log) == {
        blind: "reference_unknown",
        not_a_decision: "reference_unknown",
        proposal: "reference_unknown",
        bad_update: "reference_unknown",
    }


def test_implements_is_not_restricted_by_scope() -> None:
    log = base()
    billing, search = initiative(log, "Billing"), initiative(log, "Search")
    elsewhere = decision(log, scope=search)
    t = create(log, billing, implements=[elsewhere])
    doc = state(log)
    assert doc["tasks"][t]["implements"] == [elsewhere]
    assert doc["decisions"][elsewhere]["implemented_by"] == [t]


def test_implements_is_inherited_then_replaced_then_cleared() -> None:
    log = base()
    init = initiative(log)
    d1, d2 = decision(log, subject="one"), decision(log, subject="two")
    proposal = propose(log, init, implements=[d1])
    inherited = create(log, init, proposal=proposal)
    own = create(log, init, proposal=propose(log, init, implements=[d1]), implements=[d2])
    doc = state(log)
    assert doc["tasks"][inherited]["implements"] == [d1]
    assert doc["tasks"][own]["implements"] == [d2]
    replaced = update(log, inherited, log.person("p_luis"), {"implements": sorted([d1, d2])})
    update(log, inherited, log.person("p_luis"), {"title": "Renamed"})
    doc = state(log)
    assert doc["tasks"][inherited]["implements"] == sorted([d1, d2])
    assert doc["tasks"][inherited]["title"] == "Renamed"
    assert doc["decisions"][d2]["implemented_by"] == [inherited, own]
    update(log, inherited, log.person("p_luis"), {"implements": []})
    doc = state(log)
    assert doc["tasks"][inherited]["implements"] == []
    assert doc["decisions"][d1]["implemented_by"] == []
    assert "implementation" not in doc["decisions"][d1]
    assert state(log, until=replaced)["decisions"][d1]["implemented_by"] == [inherited]


# -- task.updated authority -------------------------------------------------------------


def test_person_updates_with_dev_or_decider_in_the_task_initiative() -> None:
    log = base()
    init = initiative(log)
    t = create(log, init)
    for person, role, scope in (
        ("p_ana", "dev", init),
        ("p_eva", "decider", "team"),
        ("p_obs", "observer", "team"),
    ):
        log.onboard("p_luis", person, [role], scope=scope)
    by_dev = update(log, t, log.person("p_ana"), {"title": "Dev"})
    update(log, t, log.person("p_eva"), {"title": "Decider"})
    by_observer = update(log, t, log.person("p_obs"), {"title": "Observer"})
    unknown = update(log, init, log.person("p_luis"), {"title": "Not a task"})
    assert invalid(log) == {by_observer: "role_missing", unknown: "reference_unknown"}
    assert state(log, until=by_dev)["tasks"][t]["title"] == "Dev"
    assert state(log)["tasks"][t]["title"] == "Decider"


def test_system_updates_only_the_tasks_of_its_tracked_proposals() -> None:
    log = base()
    init = initiative(log)
    d = decision(log)
    proposal = propose(log, init, shortcut(), anchors=[STORY])
    t = create(log, init, proposal=proposal)
    plain = create(log, init)
    same_item = {**STORY, "url": "https://app.shortcut.com/org/story/123"}
    update(log, t, shortcut(), {"title": "Renamed"}, anchors=[same_item])
    other = update(log, t, shortcut(), {"title": "Other"}, anchors=[OTHER_STORY])
    bare = update(log, t, shortcut(), {"title": "Bare"})
    untracked = update(log, plain, shortcut(), {"title": "Plain"}, anchors=[STORY])
    linking = update(log, t, shortcut(), {"implements": [d]}, anchors=[STORY])
    assert invalid(log) == {
        other: "not_tracked",
        bare: "not_tracked",
        untracked: "not_tracked",
        linking: "role_missing",
    }
    doc = state(log)
    assert doc["tasks"][t]["title"] == "Renamed"
    assert doc["tasks"][t]["implements"] == []


def test_concurrent_updates_are_not_conflicts() -> None:
    log = base()
    init = initiative(log)
    t = create(log, init)
    fork = log.heads()
    first = update(log, t, log.person("p_luis"), {"title": "First"}, parents=fork)
    second = update(log, t, log.person("p_luis"), {"title": "Second"}, parents=fork)
    doc = state(log)
    ids = order(log.events)  # the later in canonical order holds
    assert doc["conflicts"] == []
    assert doc["tasks"][t]["title"] == (
        "Second" if ids.index(second) > ids.index(first) else "First"
    )


# -- briefs ------------------------------------------------------------------------------


def test_brief_is_the_latest_content_of_the_task() -> None:
    log = base()
    init = initiative(log)
    proposal = propose(log, init, content=content("proposed"))
    t = create(log, init, proposal=proposal)
    assert state(log)["tasks"][t]["brief"] == shown(proposal, "proposed")
    edited = update(log, t, log.person("p_luis"), {}, content=content("edited"))
    update(log, t, log.person("p_luis"), {"title": "No brief"})
    assert state(log)["tasks"][t]["brief"] == shown(edited, "edited")
    own = create(
        log, init, proposal=propose(log, init, content=content("p")), content=content("own")
    )
    assert state(log)["tasks"][own]["brief"] == shown(own, "own")
    assert "content" not in state(log)["tasks"][own]
    plain = create(log, init)
    assert "brief" not in state(log)["tasks"][plain]


def test_rejected_update_keeps_the_brief() -> None:
    log = base()
    init = initiative(log)
    t = create(log, init, content=content("own"))
    log.onboard("p_luis", "p_obs", ["observer"])
    refused = update(log, t, log.person("p_obs"), {}, content=content("refused"))
    assert invalid(log) == {refused: "role_missing"}
    assert state(log)["tasks"][t]["brief"] == shown(t, "own")


def test_initiative_brief_and_suppression() -> None:
    log = base()
    init = initiative(log)
    assert "brief" not in state(log)["initiatives"][init]
    briefed = log.emit(
        "initiative.updated",
        log.person("p_luis"),
        {"initiative": init, "changes": {}},
        content=content("plan"),
    )["id"]
    log.emit(
        "initiative.updated",
        log.person("p_luis"),
        {"initiative": init, "changes": {"title": "Billing v2"}},
    )
    doc = state(log)
    assert doc["initiatives"][init]["brief"] == shown(briefed, "plan")
    assert doc["initiatives"][init]["title"] == "Billing v2"
    log.emit("content.suppressed", log.person("p_luis"), {"key_scope": content("x")["key_scope"]})
    doc = state(log)
    assert doc["initiatives"][init]["brief"] == shown(briefed, "plan", suppressed=True)


# -- implementation of a decision -----------------------------------------------------------


def deliver(log: Any, kind: str, ref: Any, **data: Any) -> str:
    payload = {"kind": kind, "repo": API, "ref": ref, "anchors": [], **data}
    return str(log.emit("delivery.observed", log.system("n_shortcut"), payload)["id"])


def test_implementation_follows_the_tasks_that_are_not_cancelled() -> None:
    log = base()
    init = initiative(log)
    d = decision(log)
    alone = decision(log, subject="no tasks")
    log.emit("decision.signed", log.person("p_luis"), {"proposal": d, "choice": 0})
    first = create(log, init, implements=[d])
    second = create(log, init, implements=[d])
    doc = state(log)
    assert doc["decisions"][d]["implemented_by"] == [first, second]
    assert doc["decisions"][d]["implementation"] == "pending"
    assert doc["decisions"][alone]["implemented_by"] == []
    assert "implementation" not in doc["decisions"][alone]
    log.emit("session.started", log.agent("p_luis"), {"task": first, "trace_level": 2})
    assert state(log)["decisions"][d]["implementation"] == "in_progress"
    deliver(log, "pr_opened", 7, task=first)
    deliver(log, "pr_merged", 7, merge_commit="m" * 40)
    doc = state(log)
    assert doc["tasks"][first]["state"] == "done"
    assert doc["decisions"][d]["implementation"] == "in_progress"
    log.emit("task.cancelled", log.person("p_luis"), {"task": second})
    doc = state(log)
    assert doc["decisions"][d]["implemented_by"] == [first, second]
    assert doc["decisions"][d]["implementation"] == "done"
    log.emit("task.cancelled", log.person("p_luis"), {"task": first})
    assert "implementation" not in state(log)["decisions"][d]


def test_a_blocked_task_without_sessions_has_not_started() -> None:
    log = base()
    init = initiative(log)
    d = decision(log)
    blocker = create(log, init)
    blocked = create(log, init, implements=[d])
    proposal = log.emit(
        "dependency.proposed",
        log.agent("p_luis"),
        {"from": blocked, "to": blocker, "origin": "declared", "anchors": []},
    )["id"]
    log.emit("dependency.confirmed", log.person("p_luis"), {"proposal": proposal})
    doc = state(log)
    assert doc["tasks"][blocked]["state"] == "blocked"
    assert doc["decisions"][d]["implementation"] == "pending"
