"""The Task view's and the task context's reads of a State document (decisions 0060, 0108).

Why a task is in its state (the conditions of docs/specs/01-core.md, "Task",
that hold), the events of its timeline in canonical order, the decisions in its
scope, the decisions it implements and the open questions about it, its
attempts and dependencies, the gate results on it and on its PRs, and what a
person may sign on it.
"""

from typing import Any

import pytest
from agatha_core.projection import project
from agatha_core.task_view import (
    implemented_decisions,
    initiative_actions,
    initiative_decisions,
    open_questions,
    task_actions,
    task_attempts,
    task_basis,
    task_decisions,
    task_dependencies,
    task_events,
    task_gate_results,
    team_actions,
)
from test_inbox import API, FILE, World, gate_evaluation

COMMIT = {"kind": "commit", "repo": API, "sha": "c1"}
PR = {"kind": "pr", "repo": API, "number": 7}


class Task:
    """One task of initiative A worked on by p_ana's agent, and what happens to it."""

    def __init__(self) -> None:
        self.world = World()
        self.log = self.world.log
        self.id = self.world.task(self.world.a)
        self.other = self.world.task(self.world.a)

    def session(self, task: str | None = None) -> str:
        data = {"task": task or self.id, "trace_level": 2}
        return str(self.log.emit("session.started", self.log.agent("p_ana"), data)["id"])

    def system(self, type_: str, data: dict[str, Any]) -> str:
        return self.world.emit(type_, "", data)

    def deliver(self, kind: str, ref: Any, anchors: list[Any], **data: Any) -> str:
        return self.system(
            "delivery.observed", {"kind": kind, "repo": API, "ref": ref, "anchors": anchors, **data}
        )

    def doc(self) -> dict[str, Any]:
        return self.world.doc()

    def events(self) -> list[dict[str, Any]]:
        # The store's canonical order is the projection's: the log order here.
        events: list[dict[str, Any]] = self.log.events
        return events


def close_gate(task: Task) -> str:
    return task.world.emit(
        "gate.configured", "p_luis", {"point": "close", "rules": [], "strict": False}
    )


def test_basis_names_the_conditions_of_each_state() -> None:
    task = Task()
    assert task_basis(task.doc(), task.id) == [{"code": "no_session"}]

    session = task.session()
    assert task.doc()["tasks"][task.id]["state"] == "in_progress"
    assert task_basis(task.doc(), task.id) == [{"code": "no_pr", "sessions": 1}]

    task.deliver("commit", "c1", [COMMIT], session=session)
    task.deliver("pr_opened", 7, [PR, COMMIT])
    assert task.doc()["tasks"][task.id]["state"] == "in_review"
    assert task_basis(task.doc(), task.id) == [
        {"code": "pr_open", "repo": API, "number": 7},
        {"code": "no_close_gate"},
    ]

    gate = close_gate(task)
    task.deliver("pr_merged", 7, [PR], merge_commit="m1")
    doc = task.doc()
    assert doc["tasks"][task.id]["state"] == "in_review"  # the close gate has not passed
    assert task_basis(doc, task.id) == [
        {"code": "pr_merged", "repo": API, "number": 7},
        {"code": "close_gate", "gate": gate, "result": None},
    ]
    gate_evaluation(task.world, gate, task.id, "failed", [])
    assert task_basis(task.doc(), task.id)[1] == {
        "code": "close_gate",
        "gate": gate,
        "result": "failed",
    }

    gate_evaluation(task.world, gate, task.id, "passed", [], commit="c2")
    doc = task.doc()
    assert doc["tasks"][task.id]["state"] == "done"
    assert task_basis(doc, task.id) == [
        {"code": "pr_merged", "repo": API, "number": 7},
        {"code": "close_gate", "gate": gate, "result": "passed"},
    ]

    task.deliver("deployment", "prod-1", [{"kind": "commit", "repo": API, "sha": "m1"}])
    doc = task.doc()
    assert doc["tasks"][task.id]["state"] == "deployed"
    assert task_basis(doc, task.id)[-1] == {"code": "deployed"}

    cancelled = task.world.emit("task.cancelled", "p_luis", {"task": task.id})
    assert task_basis(task.doc(), task.id) == [{"code": "cancelled", "event": cancelled}]


def test_basis_lists_the_close_gates_the_projection_counts() -> None:
    # A replaced gate counts at no point (SPEC section 8, "Gates"): not in the basis either.
    task = Task()
    session = task.session()
    task.deliver("commit", "c1", [COMMIT], session=session)
    task.deliver("pr_merged", 7, [PR, COMMIT], merge_commit="m1")
    old = close_gate(task)
    gate_evaluation(task.world, old, task.id, "failed", [])
    data = {"point": "close", "rules": [], "strict": False, "replaces": old}
    new = task.world.emit("gate.configured", "p_luis", data)
    doc = task.doc()
    assert doc["tasks"][task.id]["state"] == "in_review"
    assert task_basis(doc, task.id) == [
        {"code": "pr_merged", "repo": API, "number": 7},
        {"code": "close_gate", "gate": new, "result": None},
    ]
    gate_evaluation(task.world, new, task.id, "passed", [])
    doc = task.doc()
    assert doc["tasks"][task.id]["state"] == "done"
    assert task_basis(doc, task.id)[1:] == [{"code": "close_gate", "gate": new, "result": "passed"}]
    # Retiring a gate replaces it with one without rules, a close gate to pass too.
    retired = task.world.emit("gate.configured", "p_luis", {**data, "replaces": new})
    assert task_basis(task.doc(), task.id)[1:] == [
        {"code": "close_gate", "gate": retired, "result": None}
    ]


def test_basis_of_a_blocked_task_names_its_blockers_and_their_states() -> None:
    task = Task()
    task.session()
    proposal = task.world.emit(
        "dependency.proposed", "p_ana", {"from": task.id, "to": task.other, "origin": "declared",
                                        "anchors": []},
    )  # fmt: skip
    assert task_basis(task.doc(), task.id) == [{"code": "no_pr", "sessions": 1}]
    task.world.emit("dependency.confirmed", "p_luis", {"proposal": proposal})
    doc = task.doc()
    assert doc["tasks"][task.id]["state"] == "blocked"
    assert task_basis(doc, task.id) == [{"code": "blocked_by", "task": task.other, "state": "open"}]


def test_a_list_confirmation_is_about_each_task_its_dependencies_name() -> None:
    task = Task()
    third = task.world.task(task.world.a)

    def depends(source: str, target: str) -> str:
        data = {"from": source, "to": target, "origin": "declared", "anchors": []}
        return task.world.emit("dependency.proposed", "p_ana", data)

    on_task, elsewhere = depends(task.id, task.other), depends(third, task.other)
    listed = task.world.emit(
        "dependency.confirmed", "p_luis", {"proposals": sorted([on_task, elsewhere])}
    )
    doc = task.doc()
    assert doc["tasks"][task.id]["blocked_by"] == [task.other]
    assert listed in task_events(doc, task.events(), task.id)
    assert listed in task_events(doc, task.events(), third)


def test_timeline_holds_the_events_about_the_task_in_canonical_order() -> None:
    task = Task()
    session = task.session()
    elsewhere = task.session(task.other)
    attempt = str(
        task.log.emit(
            "attempt.recorded",
            task.log.agent("p_ana"),
            {"session": session, "result": "discarded", "anchors": [FILE], "note": "too slow"},
        )["id"]
    )
    commit = task.deliver("commit", "c1", [COMMIT], session=session)
    opened = task.deliver("pr_opened", 7, [PR, COMMIT])  # linked through its commit only
    run = {"kind": "ci", "provider": "github-actions", "run": 1}
    ci = task.system(
        "evidence.recorded", {"kind": "ci", "result": "success", "refs": [run, COMMIT]}
    )
    gate = task.world.emit("gate.configured", "p_luis", {"point": "merge", "rules": [],
                                                          "strict": False})  # fmt: skip
    on_pr = gate_evaluation(task.world, gate, PR, "passed", [])
    on_task = gate_evaluation(task.world, gate, task.id, "passed", [])
    merged = task.deliver("pr_merged", 7, [PR], merge_commit="m1")
    deployed = task.deliver("deployment", "prod-1", [{"kind": "commit", "repo": API, "sha": "m1"}])
    proposal = task.world.emit(
        "dependency.proposed", "p_ana", {"from": task.other, "to": task.id, "origin": "declared",
                                        "anchors": []},
    )  # fmt: skip
    confirmed = task.world.emit("dependency.confirmed", "p_luis", {"proposal": proposal})
    # Not about the task: another task's session, evidence and PR, a deployment of other commits.
    task.system("evidence.recorded", {"kind": "tests", "result": "ok", "refs": [],
                                      "session": elsewhere})  # fmt: skip
    task.deliver("pr_opened", 8, [{"kind": "pr", "repo": API, "number": 8}], session=elsewhere)
    task.deliver("deployment", "prod-2", [{"kind": "commit", "repo": API, "sha": "x9"}])
    ended = str(task.log.emit("session.ended", task.log.agent("p_ana"), {"session": session})["id"])
    cancelled = task.world.emit("task.cancelled", "p_luis", {"task": task.id})

    assert task_events(task.doc(), task.events(), task.id) == [
        task.id,
        session,
        attempt,
        commit,
        opened,
        ci,
        on_pr,
        on_task,
        merged,
        deployed,
        proposal,
        confirmed,
        ended,
        cancelled,
    ]
    with pytest.raises(KeyError):
        task_events(task.doc(), task.events(), "sha256:" + "0" * 64)


def test_timeline_starts_with_the_proposal_the_task_accepted() -> None:
    world = World()
    proposal = world.emit("task.proposed", "p_ana", {"initiative": world.a, "title": "T"})
    task = world.emit("task.created", "p_luis", {"initiative": world.a, "title": "T",
                                                 "proposal": proposal})  # fmt: skip
    assert task_events(world.doc(), world.log.events, task) == [proposal, task]


def test_extra_fields_of_other_types_do_not_break_the_timeline() -> None:
    # The catalog allows extra fields: a signal may carry an object in `session`.
    task = Task()
    task.world.emit("signal.raised", "p_ana", {"severity": 1, "reason": "r", "anchors": [],
                                               "session": {"id": task.id}})  # fmt: skip
    assert task_events(task.doc(), task.events(), task.id) == [task.id]


def test_an_event_without_authority_stays_on_the_timeline() -> None:
    # p_dora observes: her cancellation is valid in form, invalid by authority.
    task = Task()
    refused = task.world.emit("task.cancelled", "p_dora", {"task": task.id})
    doc = task.doc()
    assert [i["event"] for i in doc["invalid_by_authority"]] == [refused]
    assert doc["tasks"][task.id]["state"] == "open"
    assert task_events(doc, task.events(), task.id) == [task.id, refused]


def test_decisions_in_scope_are_the_teams_and_the_initiatives_not_rejected() -> None:
    task = Task()
    team_wide = task.world.decision()
    scoped = task.world.decision(scope=task.world.a)
    task.world.decision(scope=task.world.b)
    rejected = task.world.decision(scope=task.world.a)
    task.world.emit("decision.rejected", "p_luis", {"proposal": rejected})
    assert task_decisions(task.doc(), task.events(), task.id) == [team_wide, scoped]


def test_gate_results_on_the_task_and_its_prs() -> None:
    task = Task()
    session = task.session()
    task.deliver("pr_opened", 7, [PR], session=session)
    gate = task.world.emit("gate.configured", "p_luis", {"point": "merge", "rules": [],
                                                          "strict": False})  # fmt: skip
    on_pr = gate_evaluation(task.world, gate, PR, "failed", [])
    on_task = gate_evaluation(task.world, gate, task.id, "passed", [])
    elsewhere = gate_evaluation(task.world, gate, task.other, "failed", [])
    gate_evaluation(task.world, gate, {"kind": "pr", "repo": API, "number": 9}, "failed", [])
    assert task_gate_results(task.doc(), task.id) == {
        gate: {
            "pr:github.com/org/api#7": {"result": "failed", "evaluation": on_pr},
            task.id: {"result": "passed", "evaluation": on_task},
        }
    }
    assert task_gate_results(task.doc(), task.other) == {
        gate: {task.other: {"result": "failed", "evaluation": elsewhere}}
    }


def test_devs_and_deciders_of_its_scope_may_update_a_task_and_cancel_it_not_finished() -> None:
    task = Task()
    doc = task.doc()
    both = ["task.updated", "task.cancelled"]
    for person in ("p_luis", "p_ana", "p_bea", "p_cruz", "p_eli"):
        assert task_actions(doc, task.id, person) == both, person
    for person in ("p_dora", "p_gus", "p_hugo", "p_nobody"):
        assert task_actions(doc, task.id, person) == [], person
    with pytest.raises(KeyError):
        task_actions(doc, "sha256:" + "0" * 64, "p_luis")

    # Not cancelled once it is done (spec question 0012) or cancelled; still updated,
    # since an update changes no state (decision 0121).
    session = task.session()
    task.deliver("pr_merged", 7, [PR], session=session, merge_commit="m1")
    doc = task.doc()
    assert doc["tasks"][task.id]["state"] == "done"
    assert task_actions(doc, task.id, "p_luis") == ["task.updated"]
    assert task_actions(doc, task.other, "p_luis") == both
    task.world.emit("task.cancelled", "p_luis", {"task": task.other})
    assert task_actions(task.doc(), task.other, "p_luis") == ["task.updated"]


def test_deciders_update_an_initiative_and_devs_create_tasks_in_it_until_it_is_cancelled() -> None:
    task = Task()
    world = task.world
    doc = task.doc()
    expected = {
        "p_luis": ["initiative.updated", "task.created"],
        "p_bea": ["initiative.updated"],
        "p_cruz": ["initiative.updated"],
        "p_ana": ["task.created"],
        "p_eli": ["task.created"],
    }
    for person in ("p_luis", "p_bea", "p_cruz", "p_ana", "p_eli"):
        assert initiative_actions(doc, world.a, person) == expected[person], person
    for person in ("p_dora", "p_gus", "p_hugo", "p_nobody"):
        assert initiative_actions(doc, world.a, person) == [], person
    assert initiative_actions(doc, world.b, "p_hugo") == ["initiative.updated"]
    assert initiative_actions(doc, world.b, "p_eli") == []
    with pytest.raises(KeyError):
        initiative_actions(doc, "sha256:" + "0" * 64, "p_luis")

    world.emit("initiative.cancelled", "p_luis", {"initiative": world.b})
    assert task.doc()["initiatives"][world.b]["state"] == "cancelled"
    assert initiative_actions(task.doc(), world.b, "p_luis") == []


def test_team_deciders_may_create_initiatives() -> None:
    doc = Task().doc()
    for person in ("p_luis", "p_bea"):
        assert team_actions(doc, person) == ["initiative.created"], person
    for person in ("p_cruz", "p_hugo", "p_ana", "p_eli", "p_dora", "p_gus", "p_nobody"):
        assert team_actions(doc, person) == [], person


def test_decisions_a_new_task_of_an_initiative_may_implement() -> None:
    task = Task()
    world = task.world
    team = world.decision()
    in_a = world.decision(scope=world.a)
    in_b = world.decision(scope=world.b)
    rejected = world.decision()
    world.emit("decision.rejected", "p_luis", {"proposal": rejected})
    doc = task.doc()
    ids = [e["id"] for e in task.events()]
    assert initiative_decisions(doc, ids, world.a) == [team, in_a]
    assert initiative_decisions(doc, ids, world.b) == [team, in_b]
    assert initiative_decisions(doc, reversed(ids), world.a) == [in_a, team]
    assert task_decisions(doc, task.events(), task.id) == initiative_decisions(doc, ids, world.a)


def test_reads_do_not_change_the_state() -> None:
    task = Task()
    task.session()
    before = project(task.events()).to_json()
    doc = task.doc()
    task_basis(doc, task.id)
    task_events(doc, task.events(), task.id)
    task_decisions(doc, task.events(), task.id)
    task_gate_results(doc, task.id)
    task_actions(doc, task.id, "p_luis")
    initiative_actions(doc, task.world.a, "p_luis")
    team_actions(doc, "p_luis")
    initiative_decisions(doc, [e["id"] for e in task.events()], task.world.a)
    implemented_decisions(doc, task.id)
    open_questions(doc, task.events(), task.id)
    task_attempts(doc, task.events(), task.id)
    task_dependencies(doc, task.id)
    assert project(task.events()).to_json() == before
    assert doc == task.doc()


# -- what a session with no prior context reads (decision 0108) ----------------------

RULE = {"kind": "must_not_depend", "from": "core/**", "to": "node/**"}


def implementing(task: Task, *decisions: str) -> str:
    data = {"initiative": task.world.a, "title": "Apply", "implements": sorted(decisions)}
    return task.world.emit("task.created", "p_luis", data)


def test_implemented_decisions_show_the_choice_the_rule_and_where_the_chain_ends() -> None:
    task = Task()
    world = task.world
    signed = world.decision(rule=RULE)
    world.emit("decision.signed", "p_luis", {"proposal": signed, "choice": 1})
    open_one = world.decision(scope=world.a)
    replaced = world.decision()
    world.emit("decision.signed", "p_luis", {"proposal": replaced, "choice": 0})
    successor = world.decision()
    world.emit("decision.superseded", "p_luis", {"original": replaced, "by": successor})
    world.emit("decision.signed", "p_luis", {"proposal": successor, "choice": 1})
    applying = implementing(task, signed, open_one, replaced)
    doc = task.doc()

    found = {d["id"]: d for d in implemented_decisions(doc, applying)}
    assert [d["id"] for d in implemented_decisions(doc, applying)] == sorted(found)
    assert found[signed] | {"alternatives": None} == {
        "id": signed,
        "subject": "Retries",
        "scope": "team",
        "state": "signed",
        "alternatives": None,
        "recommended": 0,
        "choice": 1,
        "chosen": "queue",
        "rule": RULE,
        "in_force": True,
        "implementation": "pending",
    }
    assert found[open_one]["state"] == "proposed"
    assert "choice" not in found[open_one] and "rule" not in found[open_one]
    assert found[replaced]["state"] == "superseded"
    assert found[replaced]["superseded_by"] == successor
    assert found[replaced]["chain_end"] == {"id": successor, "state": "signed"}
    assert implemented_decisions(doc, task.id) == []


def test_open_questions_are_the_open_decisions_it_implements_anchors_or_scopes() -> None:
    task = Task()
    world = task.world
    implemented = world.decision()
    anchored = world.emit(
        "decision.proposed",
        "p_ana",
        {
            "subject": "Anchored",
            "alternatives": ["a", "b"],
            "recommended": 0,
            "scope": "team",
            "anchors": [{"kind": "task", "task": task.id}],
        },
    )
    scoped = world.decision(scope=world.a)
    world.decision(scope=world.b)  # another initiative's
    world.decision()  # the team's, not about this task
    signed = world.decision(scope=world.a)
    world.emit("decision.signed", "p_luis", {"proposal": signed, "choice": 0})
    world.emit(
        "task.updated", "p_luis", {"task": task.id, "changes": {"implements": [implemented]}}
    )
    questions = open_questions(task.doc(), task.events(), task.id)
    assert [(q["id"], q["why"]) for q in questions] == [
        (implemented, ["implements"]),
        (anchored, ["anchor"]),
        (scoped, ["initiative"]),
    ]
    assert questions[0] == {
        "id": implemented,
        "subject": "Retries",
        "scope": "team",
        "state": "proposed",
        "why": ["implements"],
    }


def test_attempts_are_those_of_its_sessions_with_note_and_anchors() -> None:
    task = Task()
    mine, other = task.session(), task.session(task.other)
    log = task.log
    first = log.emit(
        "attempt.recorded",
        log.agent("p_ana"),
        {"session": mine, "result": "discarded", "anchors": [FILE], "note": "too slow"},
    )
    log.emit(
        "attempt.recorded",
        log.agent("p_ana"),
        {"session": other, "result": "accepted", "anchors": []},
    )
    second = log.emit(
        "attempt.recorded",
        log.agent("p_ana"),
        {"session": mine, "result": "accepted", "anchors": []},
    )
    # Another agent may not record attempts in p_ana's session: invalid by authority.
    log.emit(
        "attempt.recorded",
        log.agent("p_luis"),
        {"session": mine, "result": "accepted", "anchors": []},
    )
    assert task_attempts(task.doc(), task.events(), task.id) == [
        {
            "id": first["id"],
            "session": mine,
            "result": "discarded",
            "note": "too slow",
            "anchors": [FILE],
            "ms": first["clock"]["ms"],
        },
        {
            "id": second["id"],
            "session": mine,
            "result": "accepted",
            "anchors": [],
            "ms": second["clock"]["ms"],
        },
    ]


def test_dependencies_on_both_sides_with_the_other_tasks_title_and_state() -> None:
    task = Task()
    third = task.world.task(task.world.a)
    data = {"origin": "declared", "anchors": []}
    on_other = task.world.emit(
        "dependency.proposed", "p_ana", {"from": task.id, "to": task.other, **data}
    )
    task.world.emit("dependency.confirmed", "p_luis", {"proposal": on_other})
    on_me = task.world.emit("dependency.proposed", "p_ana", {"from": third, "to": task.id, **data})
    withdrawn = task.world.emit(
        "dependency.proposed", "p_ana", {"from": task.id, "to": third, **data}
    )
    task.world.emit("dependency.confirmed", "p_luis", {"proposal": withdrawn})
    task.world.emit("dependency.withdrawn", "p_luis", {"dependency": withdrawn})
    found = task_dependencies(task.doc(), task.id)
    assert found == {
        "depends_on": [
            {
                "dependency": on_other,
                "state": "confirmed",
                "origin": "declared",
                "task": task.other,
                "title": "T",
                "task_state": "open",
            }
        ],
        "blocks": [
            {
                "dependency": on_me,
                "state": "proposed",
                "origin": "declared",
                "task": third,
                "title": "T",
                "task_state": "open",
            }
        ],
    }
    with pytest.raises(KeyError):
        task_dependencies(task.doc(), "sha256:" + "0" * 64)
