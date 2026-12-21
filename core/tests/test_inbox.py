"""Inbox in the projection: open items, who sees them, order, anchors and evidence.

Readings that docs/specs/04-decisions-inbox.md leaves open are listed in
docs/spec-questions/0007-inbox-items.md.
"""

from typing import Any

from agatha_core.projection import (
    PROJECTION_VERSION,
    conflict_actions,
    decision_actions,
    project,
)
from testkit import log_builder

API = "github.com/org/api"
FILE = {"kind": "file", "repo": API, "path": "src/pay.py", "commit": "c0"}
AGENT_TYPES = {"signal.raised", "decision.proposed", "task.proposed", "dependency.proposed"}
SYSTEM_TYPES = {"queue.proposed", "gate.evaluated", "evidence.recorded", "delivery.observed"}


class World:
    """A team with people in several roles and scopes, and two initiatives.

    p_luis: admin, decider, dev (team)   p_ana: dev (team), agent key
    p_bea: decider (team)                p_cruz: decider (initiative A)
    p_dora: observer (team)              p_eli: dev (initiative A)
    p_gus: admin (team)                  p_hugo: decider (initiative B)
    """

    def __init__(self) -> None:
        log = log_builder.LogBuilder()
        log.create_team("p_luis")
        log.grant("p_luis", "p_luis", "decider")
        log.grant("p_luis", "p_luis", "dev")
        log.register_node_key("p_luis", "k_luis_mac")
        log.register_node_key("p_luis", "k_ci", node="n_ci")
        self.log = log
        self.a = self.initiative("A")
        self.b = self.initiative("B")
        log.onboard("p_luis", "p_ana", ["dev"], node_key="k_ana_mac")
        log.onboard("p_luis", "p_bea", ["decider"])
        log.onboard("p_luis", "p_cruz", ["decider"], scope=self.a)
        log.onboard("p_luis", "p_dora", ["observer"])
        log.onboard("p_luis", "p_eli", ["dev"], scope=self.a)
        log.onboard("p_luis", "p_gus", ["admin"])
        log.onboard("p_luis", "p_hugo", ["decider"], scope=self.b)

    def initiative(self, title: str) -> str:
        return self.emit(
            "initiative.created", "p_luis", {"title": title, "repos": [API], "priority": 1}
        )

    def emit(self, type_: str, who: str, data: dict[str, Any], **kw: Any) -> str:
        """Agent types by `who`'s agent, system types by n_ci, the rest by `who`."""
        log = self.log
        if type_ in AGENT_TYPES:
            actor = log.agent(who)
        elif type_ in SYSTEM_TYPES:
            actor = log.system("n_ci", "agatha")
        else:
            actor = log.person(who)
        return str(log.emit(type_, actor, data, **kw)["id"])

    def basis(self) -> dict[str, Any]:
        """A queue proposal's basis: the team's first event, in every event's history."""
        return {"algorithm": "queue/1", "events": [self.log.events[0]["id"]]}

    def signal(self, severity: int = 2, scope: str | None = None, **kw: Any) -> str:
        data: dict[str, Any] = {"severity": severity, "reason": "leak", "anchors": [FILE]}
        if scope is not None:
            data["scope"] = scope
        return self.emit("signal.raised", "p_ana", data, **kw)

    def decision(self, scope: str = "team", rule: Any = None, **kw: Any) -> str:
        data = {
            "subject": "Retries",
            "alternatives": ["backoff", "queue"],
            "recommended": 0,
            "scope": scope,
            "anchors": [FILE],
        }
        if rule is not None:
            data["rule"] = rule
        return self.emit("decision.proposed", "p_ana", data, **kw)

    def task(self, initiative: str) -> str:
        return self.emit("task.created", "p_luis", {"initiative": initiative, "title": "T"})

    def doc(self) -> dict[str, Any]:
        return project(self.log.events).as_dict()

    def inbox(self) -> dict[str, dict[str, Any]]:
        """Items by subject (each subject opens at most one item in these tests)."""
        return {item["subject"]: item for item in self.doc()["inbox"]}


def test_state_carries_its_projection_version() -> None:
    assert World().doc()["projection_version"] == PROJECTION_VERSION
    assert project([]).as_dict()["inbox"] == []


def test_signal_raised_by_an_agent_goes_to_deciders_of_its_scope_only() -> None:
    world = World()
    team_signal = world.signal(severity=3)
    a_signal = world.signal(severity=1, scope=world.a)
    inbox = world.inbox()
    assert inbox[team_signal] == {
        "kind": "signal",
        "subject": team_signal,
        "scope": "team",
        "severity": 3,
        "opened_by": team_signal,
        "ms": world.log.by_id[team_signal]["clock"]["ms"],
        "to": ["p_bea", "p_luis"],
        "anchors": [FILE],
        "evidence": [],
    }
    # Team deciders and deciders of initiative A; not devs, observers, admins or B.
    assert inbox[a_signal]["to"] == ["p_bea", "p_cruz", "p_luis"]
    assert inbox[a_signal]["scope"] == world.a


def test_handled_signals_and_revoked_deciders_leave_the_inbox() -> None:
    world = World()
    handled, open_ = world.signal(), world.signal()
    world.emit("signal.handled", "p_luis", {"signal": handled, "action": "rotated"})
    world.log.revoke("p_luis", "p_bea", "decider")
    inbox = world.inbox()
    assert handled not in inbox
    assert inbox[open_]["to"] == ["p_luis"]


def test_proposed_decisions_go_to_deciders_until_signed_or_rejected() -> None:
    world = World()
    signed, rejected = world.decision(), world.decision()
    in_b = world.decision(scope=world.b)
    world.emit("decision.signed", "p_luis", {"proposal": signed, "choice": 0})
    world.emit("decision.rejected", "p_bea", {"proposal": rejected})
    inbox = world.inbox()
    assert signed not in inbox and rejected not in inbox
    item = inbox[in_b]
    assert (item["kind"], item["scope"], item["severity"]) == ("decision", world.b, 0)
    assert item["to"] == ["p_bea", "p_hugo", "p_luis"]
    assert item["anchors"] == [FILE]


def test_task_proposals_go_to_devs_of_the_initiative_until_a_task_is_created() -> None:
    world = World()
    taken = world.emit("task.proposed", "p_ana", {"initiative": world.a, "title": "Retry"})
    waiting = world.emit("task.proposed", "p_ana", {"initiative": world.b, "title": "Index"})
    task = world.emit(
        "task.created", "p_eli", {"initiative": world.a, "title": "Retry", "proposal": taken}
    )
    doc = world.doc()
    assert doc["task_proposals"][taken]["state"] == "accepted"
    assert doc["task_proposals"][taken]["task"] == task
    assert doc["task_proposals"][waiting]["state"] == "proposed"
    inbox = world.inbox()
    assert taken not in inbox
    assert inbox[waiting]["kind"] == "task_proposal"
    assert inbox[waiting]["to"] == ["p_ana", "p_luis"]  # devs of the team; p_eli is in A only


def test_task_created_from_an_unknown_proposal_is_invalid() -> None:
    world = World()
    decision = world.decision()
    bogus = world.emit(
        "task.created", "p_luis", {"initiative": world.a, "title": "T", "proposal": decision}
    )
    assert world.doc()["invalid_by_authority"] == [{"event": bogus, "reason": "reference_unknown"}]


def test_dependency_proposals_go_to_deciders_of_the_dependent_task() -> None:
    world = World()
    first, second = world.task(world.a), world.task(world.a)
    anchors = [{"kind": "symbol", "repo": API, "symbol": "pay.retry", "commit": "c0"}]
    proposed = world.emit(
        "dependency.proposed",
        "p_ana",
        {"from": second, "to": first, "origin": "code", "anchors": anchors},
    )
    confirmed = world.emit(
        "dependency.proposed",
        "p_ana",
        {"from": first, "to": second, "origin": "declared", "anchors": []},
    )
    world.emit("dependency.confirmed", "p_cruz", {"proposal": confirmed})
    inbox = world.inbox()
    assert confirmed not in inbox
    item = inbox[proposed]
    assert (item["kind"], item["scope"], item["anchors"]) == (
        "dependency_proposal",
        world.a,
        anchors,
    )
    assert item["to"] == ["p_bea", "p_cruz", "p_luis"]


def test_dependency_proposals_of_one_initiative_and_proposer_fold_into_one_item() -> None:
    world = World()
    t1, t2, t3 = world.task(world.a), world.task(world.a), world.task(world.a)
    b1, b2 = world.task(world.b), world.task(world.b)

    def depends(who: str, source: str, target: str) -> str:
        data = {"from": source, "to": target, "origin": "declared", "anchors": []}
        return world.emit("dependency.proposed", who, data)

    first = depends("p_ana", t2, t1)
    alone = depends("p_ana", b2, b1)  # the only one of initiative B: an item of its own
    second = depends("p_ana", t3, t1)
    dismissed = depends("p_ana", t3, t2)
    by_luis = depends("p_luis", t2, t3)  # another proposer: an item of its own
    third = depends("p_ana", t1, b1)
    world.emit("proposal.dismissed", "p_cruz", {"proposal": dismissed})
    items = [i for i in world.doc()["inbox"] if i["kind"].startswith("dependency")]
    assert [(i["kind"], i["subject"]) for i in items] == [
        ("dependency_proposals", first),
        ("dependency_proposal", alone),
        ("dependency_proposal", by_luis),
    ]
    group = items[0]
    assert group["proposals"] == [first, second, third]  # canonical order
    assert group["proposed_by"] == {"kind": "agent", "person": "p_ana", "tool": "claude-code"}
    assert (group["scope"], group["opened_by"], group["to"]) == (
        world.a,
        first,
        ["p_bea", "p_cruz", "p_luis"],
    )
    world.emit("dependency.confirmed", "p_cruz", {"proposals": sorted([first, second])})
    rest = [i for i in world.doc()["inbox"] if i["kind"].startswith("dependency")]
    assert [(i["kind"], i["subject"]) for i in rest] == [
        ("dependency_proposal", alone),
        ("dependency_proposal", by_luis),
        ("dependency_proposal", third),  # the last of its group stands alone
    ]


def test_queue_proposals_go_to_their_owner_and_team_deciders_until_a_confirmation_saw_them() -> (
    None
):
    world = World()
    t1, t2 = world.task(world.a), world.task(world.a)
    old = world.emit(
        "queue.proposed", "", {"person": "p_ana", "tasks": [t1, t2], "basis": world.basis()}
    )
    new = world.emit(
        "queue.proposed", "", {"person": "p_ana", "tasks": [t2, t1], "basis": world.basis()}
    )
    branch = world.log.heads()
    world.emit("queue.confirmed", "p_ana", {"proposal": new, "tasks": [t2, t1]})
    unseen = world.emit(
        "queue.proposed",
        "",
        {"person": "p_ana", "tasks": [t1], "basis": world.basis()},
        parents=branch,
    )
    other = world.emit(
        "queue.proposed", "", {"person": "p_eli", "tasks": [t1], "basis": world.basis()}
    )
    inbox = world.inbox()
    assert old not in inbox and new not in inbox
    assert inbox[unseen]["kind"] == "queue_proposal"
    assert inbox[unseen]["to"] == ["p_ana", "p_bea", "p_luis"]
    assert inbox[other]["to"] == ["p_bea", "p_eli", "p_luis"]


def test_a_queue_proposal_leaves_once_replaced_or_dismissed_and_one_of_no_task_never_comes() -> (
    None
):
    world = World()
    t1, t2 = world.task(world.a), world.task(world.a)

    def propose(person: str, tasks: list[str], **kw: Any) -> str:
        data = {"person": person, "tasks": tasks, "basis": world.basis()}
        return world.emit("queue.proposed", "", data, **kw)

    first = propose("p_ana", [t1, t2])
    assert world.inbox()[first]["person"] == "p_ana"
    second = propose("p_ana", [t2, t1])
    empty = propose("p_eli", [])
    dismissed = propose("p_luis", [t1])
    world.emit("proposal.dismissed", "p_bea", {"proposal": dismissed})  # a team decider
    inbox = world.inbox()
    assert first not in inbox and empty not in inbox and dismissed not in inbox
    assert inbox[second]["to"] == ["p_ana", "p_bea", "p_luis"]
    doc = world.doc()
    assert doc["queue_proposals"][first]["replaced_by"] == second
    assert doc["queue_proposals"][dismissed]["state"] == "dismissed"


def test_dismissed_task_and_dependency_proposals_leave_the_inbox() -> None:
    world = World()
    first, second = world.task(world.a), world.task(world.a)
    dependency = world.emit(
        "dependency.proposed",
        "p_ana",
        {"from": second, "to": first, "origin": "declared", "anchors": []},
    )
    proposal = world.emit("task.proposed", "p_ana", {"initiative": world.a, "title": "Refunds"})
    assert {dependency, proposal} <= set(world.inbox())
    world.emit("proposal.dismissed", "p_cruz", {"proposal": dependency})  # decider of A
    world.emit("proposal.dismissed", "p_eli", {"proposal": proposal})  # dev of A
    inbox = world.inbox()
    assert dependency not in inbox and proposal not in inbox
    assert world.doc()["invalid_by_authority"] == []


def test_unresolved_conflicts_go_to_admins_and_deciders_of_their_scope() -> None:
    world = World()
    proposal = world.decision(scope=world.a)
    heads = world.log.heads()
    a = world.emit("decision.signed", "p_luis", {"proposal": proposal, "choice": 0}, parents=heads)
    b = world.emit("decision.signed", "p_cruz", {"proposal": proposal, "choice": 1}, parents=heads)
    items = [i for i in world.doc()["inbox"] if i["kind"] == "conflict"]
    assert items == [
        {
            "kind": "conflict",
            "conflict": "decision_concurrent",
            "subject": proposal,
            "events": sorted([a, b]),
            "scope": world.a,
            "severity": 0,
            "opened_by": b,
            "ms": world.log.by_id[b]["clock"]["ms"],
            "to": ["p_bea", "p_cruz", "p_gus", "p_luis"],
            "anchors": [FILE],
            "evidence": [],
            "resolution": "decision.superseded",
        }
    ]
    # A conflicted decision is shown as its conflict, not as a proposal.
    assert proposal not in {i["subject"] for i in world.doc()["inbox"] if i["kind"] == "decision"}
    # A supersession by a new decision resolves it; the new decision waits for a signature.
    replacement = world.decision(scope=world.a)
    world.emit("decision.superseded", "p_bea", {"original": proposal, "by": replacement})
    assert [(i["kind"], i["subject"]) for i in world.doc()["inbox"]] == [("decision", replacement)]


def test_role_conflicts_go_to_the_scope_of_the_revoked_role() -> None:
    world = World()
    task = world.task(world.a)
    branch = world.log.heads()
    revoke = world.log.revoke("p_luis", "p_eli", "dev", scope=world.a, parents=branch)["id"]
    used = world.emit("task.cancelled", "p_eli", {"task": task}, parents=branch)
    (item,) = world.doc()["inbox"]
    assert (item["conflict"], item["subject"], item["scope"]) == (
        "role_revoked_concurrently",
        "p_eli",
        world.a,
    )
    assert item["events"] == sorted([revoke, used])
    assert item["to"] == ["p_bea", "p_cruz", "p_gus", "p_luis"]


def gate_evaluation(
    world: World, gate: str, target: Any, result: str, violations: Any, commit: str = "c1"
) -> str:
    data = {
        "gate": gate,
        "target": target,
        "commit": commit,
        "scanner_version": "s1",
        "index_hash": "h1",
        "rule_versions": [],
        "result": result,
        "violations": violations,
    }
    return world.emit("gate.evaluated", "", data)


def test_failed_gate_results_go_to_deciders_until_a_later_evaluation_passes() -> None:
    world = World()
    gate = world.emit("gate.configured", "p_luis", {"point": "merge", "rules": [], "strict": False})
    pr = {"kind": "pr", "repo": API, "number": 7}
    task = world.task(world.a)
    violations = [{"rule": gate, "anchors": [FILE]}]
    failed = gate_evaluation(world, gate, pr, "failed", violations)
    fixed = gate_evaluation(world, gate, task, "failed", violations)
    item = world.inbox()[failed]
    assert {k: item[k] for k in ("kind", "gate", "target", "result", "violations")} == {
        "kind": "rule_violation",
        "gate": gate,
        "target": pr,
        "result": "failed",
        "violations": violations,
    }
    assert (item["scope"], item["anchors"], item["to"]) == ("team", [pr], ["p_bea", "p_luis"])
    assert world.inbox()[fixed]["anchors"] == []
    gate_evaluation(world, gate, task, "passed", [], commit="c2")
    assert set(world.inbox()) == {failed}
    # The latest result decides, and only `failed` is a violation.
    gate_evaluation(world, gate, pr, "error", [], commit="c3")
    assert world.inbox() == {}


def test_rule_violations_show_their_targets_evidence_until_the_pr_closes() -> None:
    # Spec appendix A: `sessions`, closed PRs and commit evidence (decision 0040).
    world = World()
    gate = world.emit("gate.configured", "p_luis", {"point": "merge", "rules": [], "strict": False})
    first, second = world.task(world.a), world.task(world.a)
    sessions = [
        world.emit("session.started", "p_luis", {"task": t, "trace_level": 2})
        for t in (first, second)
    ]
    commit = {"kind": "commit", "repo": API, "sha": "c1"}
    pr = {"kind": "pr", "repo": API, "number": 7}
    world.emit(
        "delivery.observed",
        "",
        {
            "kind": "commit",
            "repo": API,
            "ref": "c1",
            "anchors": [commit],
            "session": sessions[0],
            "sessions": sessions,
        },
    )
    world.emit(
        "delivery.observed",
        "",
        {"kind": "pr_opened", "repo": API, "ref": 7, "anchors": [pr, commit]},
    )
    run = {"kind": "ci", "provider": "github-actions", "run": 1}
    ci = world.emit(
        "evidence.recorded",
        "",
        {"kind": "ci", "result": "failure", "refs": [run, commit], "repo": API, "ref": "1/1"},
    )
    on_pr = gate_evaluation(world, gate, pr, "failed", [])
    on_task = gate_evaluation(world, gate, second, "failed", [])
    inbox = world.inbox()
    assert inbox[on_pr]["evidence"] == [ci]
    assert inbox[on_task]["evidence"] == [ci]  # second is linked through `sessions`
    world.emit(
        "delivery.observed", "", {"kind": "pr_closed", "repo": API, "ref": 7, "anchors": [pr]}
    )
    inbox = world.inbox()
    assert on_pr not in inbox  # a PR closed without merge has nothing left to block
    assert inbox[on_task]["evidence"] == []  # and links no evidence to its tasks


def test_evidence_attached_by_refs() -> None:
    world = World()
    signal = world.signal()
    proposal = world.decision()
    ci = {"kind": "ci", "provider": "github", "run": "9"}
    attached = world.emit(
        "evidence.recorded", "", {"kind": "tests", "result": "failed", "refs": [ci, signal]}
    )
    world.emit("evidence.recorded", "", {"kind": "ci", "result": "passed", "refs": [ci]})
    inbox = world.inbox()
    assert inbox[signal]["evidence"] == [attached]
    assert inbox[proposal]["evidence"] == []


def test_order_is_severity_then_age() -> None:
    world = World()
    low = world.signal(severity=1)
    decision = world.decision()
    high = world.signal(severity=5)
    later_high = world.signal(severity=5)
    old_task = world.emit("task.proposed", "p_ana", {"initiative": world.a, "title": "x"})
    order = [i["subject"] for i in world.doc()["inbox"]]
    assert order == [high, later_high, low, decision, old_task]


# -- signals and conflicts: who raised a signal, what resolves a conflict ----------


def concurrent(world: World, *steps: tuple[str, str, dict[str, Any]]) -> list[str]:
    """Emit each (type, who, data) on the same heads, so they are pairwise concurrent."""
    heads = world.log.heads()
    return [world.emit(type_, who, data, parents=heads) for type_, who, data in steps]


def conflicts(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Open conflict items by subject (one per subject in these tests)."""
    return {i["subject"]: i for i in doc["inbox"] if i["kind"] == "conflict"}


def test_signals_record_who_raised_them() -> None:
    world = World()
    by_agent = world.signal()
    log = world.log
    data = {"severity": 1, "reason": "disputed gate", "anchors": []}
    by_system = str(log.emit("signal.raised", log.system("n_ci", "agatha"), data)["id"])
    by_person = str(log.emit("signal.raised", log.person("p_eli"), data)["id"])
    signals = world.doc()["signals"]
    assert signals[by_agent]["raised_by"] == {
        "kind": "agent",
        "person": "p_ana",
        "tool": "claude-code",
    }
    assert signals[by_system]["raised_by"] == {
        "kind": "system",
        "node": "n_ci",
        "source": "agatha",
    }
    assert signals[by_person]["raised_by"] == {"kind": "person", "person": "p_eli"}


def test_a_decision_conflict_is_resolved_by_a_supersession_unless_only_rejections_are_in_it() -> (
    None
):
    # Spec section 9: a supersession may resolve a signature concurrent with a rejection,
    # never rejections alone (spec question 0011, resolved).
    world = World()
    signed, with_rejection = world.decision(scope=world.a), world.decision(scope=world.a)
    rejected = world.decision()
    concurrent(
        world,
        ("decision.signed", "p_luis", {"proposal": signed, "choice": 0}),
        ("decision.signed", "p_cruz", {"proposal": signed, "choice": 1}),
        ("decision.signed", "p_luis", {"proposal": with_rejection, "choice": 0}),
        ("decision.rejected", "p_cruz", {"proposal": with_rejection}),
        ("decision.rejected", "p_luis", {"proposal": rejected}),
        ("decision.rejected", "p_bea", {"proposal": rejected}),
    )
    doc = world.doc()
    items = conflicts(doc)
    assert {s: i.get("resolution") for s, i in items.items()} == {
        signed: "decision.superseded",
        with_rejection: "decision.superseded",
        rejected: None,
    }
    # Deciders of the decision's scope resolve it; admins see it but cannot.
    assert items[signed]["to"] == ["p_bea", "p_cruz", "p_gus", "p_luis"]
    for person, actions in [
        ("p_cruz", ["decision.superseded"]),
        ("p_luis", ["decision.superseded"]),
        ("p_gus", []),
        ("p_hugo", []),
    ]:
        for subject in (signed, with_rejection):
            assert conflict_actions(doc, items[subject], person) == actions
            assert decision_actions(doc, subject, person) == actions
    assert conflict_actions(doc, items[rejected], "p_luis") == []
    assert decision_actions(doc, rejected, "p_luis") == []

    # What core offers is valid and resolves the conflict; the rest would be refused.
    first, second, third = (world.decision(scope=world.a) for _ in range(3))
    world.emit("decision.superseded", "p_cruz", {"original": signed, "by": first})
    world.emit("decision.superseded", "p_luis", {"original": with_rejection, "by": second})
    refused = world.emit("decision.superseded", "p_luis", {"original": rejected, "by": third})
    world.emit("decision.signed", "p_cruz", {"proposal": first, "choice": 0})
    doc = world.doc()
    assert doc["decisions"][signed]["state"] == "superseded"
    assert doc["decisions"][signed]["superseded_by"] == first
    # In force until its replacement is signed.
    assert doc["decisions"][with_rejection]["state"] == "signed"
    assert doc["decisions"][with_rejection]["pending_by"] == second
    assert set(conflicts(doc)) == {rejected}
    assert doc["invalid_by_authority"] == [{"event": refused, "reason": "decision_not_signed"}]


def test_a_queue_conflict_goes_to_team_admins_and_deciders_and_a_confirmation_resolves_it() -> None:
    world = World()
    t1, t2 = world.task(world.a), world.task(world.a)
    proposal = world.emit(
        "queue.proposed", "", {"person": "p_ana", "tasks": [t1, t2], "basis": world.basis()}
    )
    by_owner, by_decider = concurrent(
        world,
        ("queue.confirmed", "p_ana", {"proposal": proposal, "tasks": [t1, t2]}),
        ("queue.confirmed", "p_bea", {"proposal": proposal, "tasks": [t2, t1]}),
    )
    doc = world.doc()
    item = conflicts(doc)["p_ana"]
    assert (item["conflict"], item["scope"], item["events"], item["resolution"]) == (
        "queue_concurrent",
        "team",
        sorted([by_owner, by_decider]),
        "queue.confirmed",
    )
    assert item["to"] == ["p_bea", "p_gus", "p_luis"]  # not p_ana: a dev, though the owner
    for person, actions in [
        ("p_bea", ["queue.confirmed"]),
        ("p_luis", ["queue.confirmed"]),
        ("p_ana", ["queue.confirmed"]),  # the queue's owner
        ("p_gus", []),  # admin
        ("p_cruz", []),  # decider of an initiative: queues are confirmed for the team
    ]:
        assert conflict_actions(doc, item, person) == actions

    world.emit("queue.confirmed", "p_bea", {"proposal": proposal, "tasks": [t2, t1]})
    doc = world.doc()
    assert doc["inbox"] == []
    assert doc["queues"]["p_ana"]["tasks"] == [t2, t1]


def test_role_and_gate_conflicts_have_no_resolution_yet() -> None:
    # Spec appendix A: role and gate conflicts are not resolved automatically.
    world = World()
    task = world.task(world.a)
    gate = world.emit("gate.configured", "p_luis", {"point": "merge", "rules": [], "strict": False})
    branch = world.log.heads()
    world.log.revoke("p_luis", "p_eli", "dev", scope=world.a, parents=branch)
    world.emit("task.cancelled", "p_eli", {"task": task}, parents=branch)
    pr = {"kind": "pr", "repo": API, "number": 7}
    passed = gate_evaluation(world, gate, pr, "passed", [])
    failed = gate_evaluation(world, gate, pr, "failed", [])
    doc = world.doc()
    items = {i["conflict"]: i for i in doc["inbox"] if i["kind"] == "conflict"}
    assert set(items) == {"role_revoked_concurrently", "gate_disputed"}
    disputed = items["gate_disputed"]
    assert (disputed["subject"], disputed["scope"], disputed["events"]) == (
        gate,
        "team",
        sorted([passed, failed]),
    )
    assert disputed["to"] == ["p_bea", "p_gus", "p_luis"]
    for item in items.values():
        assert "resolution" not in item
        assert all(conflict_actions(doc, item, person) == [] for person in doc["persons"])


def test_rule_violations_go_to_the_deciders_of_the_scope_of_their_rules() -> None:
    # Spec question 0007, item 2 (decision 0073): the scope of the rules violated.
    world = World()
    rule = {"kind": "must_not_depend", "from": "core/**", "to": "node/**"}
    in_a, in_b = world.decision(scope=world.a, rule=rule), world.decision(scope=world.b, rule=rule)
    for decision in (in_a, in_b):
        world.emit("decision.signed", "p_luis", {"proposal": decision, "choice": 0})
    gate = world.emit(
        "gate.configured", "p_luis", {"point": "merge", "rules": [in_a, in_b], "strict": False}
    )

    def failed(number: int, *rules: str) -> str:
        target = {"kind": "pr", "repo": API, "number": number}
        violations = [{"rule": r, "kind": "must_not_depend", "anchors": [FILE]} for r in rules]
        return gate_evaluation(world, gate, target, "failed", violations)

    only_a, both, unknown = failed(7, in_a, in_a), failed(8, in_b, in_a), failed(9, "r_gone")
    inbox = world.inbox()
    shown = {s: (inbox[s]["scope"], inbox[s]["to"], inbox[s]["rules"]) for s in inbox}
    assert shown == {
        only_a: (world.a, ["p_bea", "p_cruz", "p_luis"], [in_a]),
        both: ("team", ["p_bea", "p_cruz", "p_hugo", "p_luis"], sorted([in_a, in_b])),
        unknown: ("team", ["p_bea", "p_luis"], []),
    }


def test_a_disputed_result_shows_as_its_conflict_until_a_trusted_evaluation() -> None:
    # Spec question 0007, item 8, and 0013, items 4 and 8 (decision 0072).
    world = World()
    world.log.register_node_key("p_luis", "k_dev_box", node="n_dev_box")
    gate = world.emit(
        "gate.configured",
        "p_luis",
        {"point": "merge", "rules": [], "strict": False, "evaluators": ["k_ci"]},
    )
    pr = {"kind": "pr", "repo": API, "number": 7}
    forged = {
        "gate": gate,
        "target": pr,
        "commit": "c1",
        "scanner_version": "s1",
        "index_hash": "h1",
        "rule_versions": [],
        "result": "passed",
        "violations": [],
    }
    log = world.log
    forged_id = log.emit("gate.evaluated", log.system("n_dev_box", "agatha"), forged)["id"]
    violations = [{"rule": "r1", "anchors": [FILE]}]
    reverified = gate_evaluation(world, gate, pr, "failed", violations)
    items = world.doc()["inbox"]
    assert [i["kind"] for i in items] == ["conflict"]
    assert {k: items[0][k] for k in ("conflict", "subject", "target", "events", "to")} == {
        "conflict": "gate_disputed",
        "subject": gate,
        "target": f"pr:{API}#7",
        "events": sorted([forged_id, reverified]),
        "to": ["p_bea", "p_gus", "p_luis"],
    }
    assert "resolution" not in items[0]  # no person event resolves it
    closing = gate_evaluation(world, gate, pr, "failed", violations, commit="c2")
    items = world.doc()["inbox"]
    assert [(i["kind"], i["subject"]) for i in items] == [("rule_violation", closing)]
