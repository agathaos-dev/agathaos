"""The queue algorithm `queue/1`, its reproduction from a basis and when a node proposes
(spec appendix A, "Queues"; decision 0116). The vectors in spec/vectors/projection
(`queue_basis`, `queue_confirmations`) pin the order itself; these pin the edges."""

import random
from typing import Any

import pytest
from agatha_core.projection import project
from agatha_core.proposals import list_actions, proposal_actions, proposal_kind
from agatha_core.queues import due, history, priority_key, recompute, reproduces, unblocks
from testkit import log_builder

PLANNER = {"kind": "system", "node": "n_ci", "source": "agatha"}


def base() -> Any:
    log = log_builder.LogBuilder()
    log.create_team("p_luis")
    for role in ("decider", "dev"):
        log.grant("p_luis", "p_luis", role)
    log.register_node_key("p_luis", "k_luis_mac")
    log.register_node_key("p_luis", "k_ci", node="n_ci")
    log.onboard("p_luis", "p_ana", ["dev"], node_key="k_ana_mac")
    return log


def initiative(log: Any, priority: Any = 1) -> str:
    data = {"title": "Billing", "repos": ["github.com/org/api"], "priority": priority}
    return str(log.emit("initiative.created", log.person("p_luis"), data)["id"])


def task(log: Any, init: str, title: str = "Retry") -> str:
    data = {"initiative": init, "title": title}
    return str(log.emit("task.created", log.person("p_luis"), data)["id"])


def depend(log: Any, source: str, target: str, confirm: bool = True) -> str:
    data = {"from": source, "to": target, "origin": "declared", "anchors": []}
    dependency = str(log.emit("dependency.proposed", log.agent("p_luis"), data)["id"])
    if confirm:
        log.emit("dependency.confirmed", log.person("p_luis"), {"proposal": dependency})
    return dependency


def propose(log: Any, person: str, tasks: list[str], **kw: Any) -> str:
    seen = kw.pop("seen", None) or log.heads()
    basis = {"algorithm": kw.pop("algorithm", "queue/1"), "events": seen}
    data = {"person": person, "tasks": tasks, "basis": basis}
    return str(log.emit("queue.proposed", PLANNER, data, **kw)["id"])


def doc(log: Any) -> dict[str, Any]:
    return project(log.events).as_dict()


def test_integers_order_before_labels_and_labels_by_code_point() -> None:
    found = sorted([3, "low", 1, "P0", "high", -2, "Ünder"], key=priority_key)
    assert found == [-2, 1, 3, "P0", "high", "low", "Ünder"]
    assert priority_key(True) == priority_key("True")  # never an integer


def test_unblocks_counts_waiting_tasks_through_chains_and_survives_cycles() -> None:
    tasks = {t: {"state": "open"} for t in "abcde"}
    tasks["e"]["state"] = "done"
    dependencies = {
        "1": {"from": "b", "to": "a", "state": "confirmed"},
        "2": {"from": "c", "to": "b", "state": "confirmed"},
        "3": {"from": "a", "to": "c", "state": "confirmed"},  # a cycle: a, b, c
        "4": {"from": "d", "to": "a", "state": "withdrawn"},
        "5": {"from": "e", "to": "d", "state": "confirmed"},  # a done task waits for nothing
    }
    assert unblocks(tasks, dependencies) == {"a": 2, "b": 2, "c": 2, "d": 0}


def test_in_progress_tasks_of_others_and_tasks_of_two_queues_are_left_out() -> None:
    log = base()
    init = initiative(log)
    mine, theirs, shared, free = (task(log, init, t) for t in ("mine", "theirs", "both", "free"))
    log.emit("session.started", log.agent("p_ana"), {"task": theirs, "trace_level": 2})
    log.emit("session.started", log.agent("p_luis"), {"task": mine, "trace_level": 2})
    for person in ("p_luis", "p_ana"):
        proposal = propose(log, person, [shared])
        log.emit("queue.confirmed", log.person(person), {"proposal": proposal, "tasks": [shared]})
    orders = doc(log)["queue_orders"]
    # Each person's own task in progress first; a task in both confirmed queues is in
    # another person's queue for each of them.
    assert orders == {"p_luis": [mine, free], "p_ana": [theirs, free]}


def test_persons_without_dev_or_candidates_have_no_order() -> None:
    log = base()
    log.onboard("p_luis", "p_eli", ["decider"])
    init = initiative(log)
    only = task(log, init)
    log.emit("task.cancelled", log.person("p_luis"), {"task": only})
    assert doc(log)["queue_orders"] == {}


def test_the_order_does_not_depend_on_arrival_order() -> None:
    log = base()
    first, second = initiative(log, 2), initiative(log, "p1")
    tasks = [task(log, init, f"t{n}") for n, init in enumerate([first, second] * 3)]
    depend(log, tasks[4], tasks[2])
    expected = project(log.events).to_json()
    rng = random.Random(7)
    for _ in range(5):
        events = list(log.events)
        rng.shuffle(events)
        assert project(events).to_json() == expected
    # Priority 2 before the label "p1"; t2 unblocks t4, which is blocked.
    assert doc(log)["queue_orders"]["p_ana"] == [tasks[2], tasks[0], tasks[1], tasks[3], tasks[5]]


def test_due_proposes_a_new_order_once_and_an_empty_one_only_to_replace() -> None:
    log = base()
    init = initiative(log)
    assert due(doc(log), "p_ana") is None  # no task, no proposal
    t1 = task(log, init)
    assert due(doc(log), "p_ana") == [t1]
    proposal = propose(log, "p_ana", [t1])
    assert due(doc(log), "p_ana") is None
    log.emit("proposal.dismissed", log.person("p_ana"), {"proposal": proposal})
    assert due(doc(log), "p_ana") is None  # dismissed, but still the current proposal
    log.emit("task.cancelled", log.person("p_luis"), {"task": t1})
    assert due(doc(log), "p_ana") == []
    propose(log, "p_ana", [])
    assert due(doc(log), "p_ana") is None


def test_due_reads_every_current_proposal_of_concurrent_nodes() -> None:
    log = base()
    init = initiative(log)
    t1, t2 = task(log, init), task(log, init)
    heads = log.heads()
    propose(log, "p_ana", [t2, t1], parents=heads, seen=heads)
    propose(log, "p_ana", [t1, t2], parents=heads, seen=heads)
    assert due(doc(log), "p_ana") is None
    task(log, init)
    assert due(doc(log), "p_ana") is not None


def test_recompute_reads_only_the_causal_history_of_the_basis() -> None:
    log = base()
    init = initiative(log)
    t1 = task(log, init)
    heads = log.heads()
    t2 = task(log, init)  # after the basis: not in its history
    proposal = propose(log, "p_ana", [t1], seen=heads)
    assert doc(log)["queue_orders"]["p_ana"] == [t1, t2]
    assert recompute(log.events, proposal) == [t1]
    assert reproduces(log.events, proposal) is True
    assert [e["id"] for e in history(log.events, heads)] == sorted(e["id"] for e in log.events[:-2])


def test_an_unknown_algorithm_is_not_checked() -> None:
    log = base()
    init = initiative(log)
    t1 = task(log, init)
    proposal = propose(log, "p_ana", [t1], algorithm="queue/2")
    assert recompute(log.events, proposal) is None
    assert reproduces(log.events, proposal) is None
    assert doc(log)["invalid_by_authority"] == []


def test_recompute_needs_the_whole_history() -> None:
    log = base()
    init = initiative(log)
    proposal = propose(log, "p_ana", [task(log, init)])
    with pytest.raises(KeyError):
        recompute(log.events[1:], proposal)


def test_proposal_actions_follow_the_authority_of_each_kind() -> None:
    log = base()
    log.onboard("p_luis", "p_eli", ["observer"])
    init = initiative(log)
    t1, t2 = task(log, init), task(log, init)
    offered = str(
        log.emit("task.proposed", log.agent("p_ana"), {"initiative": init, "title": "R"})["id"]
    )
    dependency = depend(log, t2, t1, confirm=False)
    queue = propose(log, "p_ana", [t1, t2])
    actions = {
        (who, what): proposal_actions(doc(log), what, who)
        for who in ("p_luis", "p_ana", "p_eli")
        for what in (offered, dependency, queue)
    }
    assert actions == {
        ("p_luis", offered): ["proposal.dismissed", "task.created"],
        ("p_luis", dependency): ["dependency.confirmed", "proposal.dismissed"],
        ("p_luis", queue): ["proposal.dismissed", "queue.confirmed"],
        ("p_ana", offered): ["proposal.dismissed", "task.created"],
        ("p_ana", dependency): [],  # a dev, not a decider
        ("p_ana", queue): ["proposal.dismissed", "queue.confirmed"],  # her queue
        ("p_eli", offered): [],
        ("p_eli", dependency): [],
        ("p_eli", queue): [],
    }
    log.emit("proposal.dismissed", log.person("p_luis"), {"proposal": dependency})
    assert proposal_actions(doc(log), dependency, "p_luis") == ["dependency.confirmed"]
    log.emit("dependency.confirmed", log.person("p_luis"), {"proposal": dependency})
    assert proposal_actions(doc(log), dependency, "p_luis") == ["dependency.withdrawn"]
    log.emit("queue.confirmed", log.person("p_ana"), {"proposal": queue, "tasks": [t2, t1]})
    assert proposal_actions(doc(log), queue, "p_ana") == ["queue.confirmed"]
    assert proposal_kind(doc(log), t1) is None
    with pytest.raises(KeyError):
        proposal_actions(doc(log), t1, "p_luis")


def test_list_actions_are_what_a_person_may_sign_on_every_proposal_of_a_list() -> None:
    log = base()
    init = initiative(log)
    t1, t2, t3 = task(log, init), task(log, init), task(log, init)
    offered = str(
        log.emit("task.proposed", log.agent("p_ana"), {"initiative": init, "title": "R"})["id"]
    )
    first = depend(log, t2, t1, confirm=False)
    second = depend(log, t3, t1, confirm=False)
    both = sorted([first, second])
    assert list_actions(doc(log), both, "p_luis") == ["dependency.confirmed", "proposal.dismissed"]
    assert list_actions(doc(log), both, "p_ana") == []  # a dev, not a decider
    # A dismissal lists proposals of any kind; a confirmation, dependencies only.
    mixed = sorted([first, offered])
    assert list_actions(doc(log), mixed, "p_luis") == ["proposal.dismissed"]
    log.emit("dependency.confirmed", log.person("p_luis"), {"proposal": second})
    assert list_actions(doc(log), both, "p_luis") == []  # nothing fits both any more
    with pytest.raises(KeyError):
        list_actions(doc(log), sorted([first, t1]), "p_luis")
