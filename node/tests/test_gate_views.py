"""Rules, gate evaluations, violations and disputes in the web's views (decision 0088).

The Decision view shows the decision's rule version and whether it is in force,
and for each gate that lists it the gate's latest evaluations (core's
`gate_evaluations`), latest first, with the violations that name the rule, who
signed each one and whether the gate trusts that key, and the gate's disputes.
The Task view shows the evaluations behind its gate results and the disputes on
the task and its PRs. The inbox shows, for a dispute, the gate and its trusted
evaluators (what closes it), and, for a rule violation, the rule versions it
names. The node only looks these up in the State and the store.
"""

from typing import Any

import pytest
from agatha_node import gates
from agatha_node.team import TeamNode
from test_decision_view import RULE, signed_by_luis
from test_gates_api import GREEN_CI, ci_key, node_key, ruled
from test_inbox_drafts import TEAM, World
from test_task_view_api import new_task, system

REPO = "github.com/acme/api"
LINE = {"kind": "file", "repo": REPO, "path": "src/payments/pay.py", "commit": "c2", "line": 12}
SYMBOL = {"kind": "symbol", "repo": REPO, "symbol": "inventory/stock().", "commit": "c2"}


@pytest.fixture
def world(tmp_path: Any, capsys: pytest.CaptureFixture[str]) -> World:
    return World(tmp_path, capsys)


def decision_view(world: World, decision: str) -> dict[str, Any]:
    response = world.client.get(f"/api/t/{TEAM}/decisions/{decision}")
    assert response.status_code == 200, response.text
    shown: dict[str, Any] = response.json()
    return shown


def task_view(world: World, task: str) -> dict[str, Any]:
    response = world.client.get(f"/api/t/{TEAM}/tasks/{task}")
    assert response.status_code == 200, response.text
    shown: dict[str, Any] = response.json()
    return shown


def evaluated(world: World, gate: str, target: Any, result: str, **extra: Any) -> str:
    data = {
        "gate": gate,
        "target": target,
        "commit": "c2",
        "scanner_version": "0.1.0+lock",
        "index_hash": "sha256:" + "4" * 64,
        "rule_versions": [],
        "result": result,
        "violations": [],
        **extra,
    }
    return system(world, "gate.evaluated", data)


def structural(rule: str) -> dict[str, Any]:
    """A violation as `agatha-scan eval` reports it (decision 0080)."""
    return {
        "rule": rule,
        "kind": "must_not_depend",
        "reason": "reference",
        "from": "src/payments/pay.py",
        "to": "src/inventory/stock.py",
        "references": 2,
        "anchors": [LINE, SYMBOL],
    }


def test_the_decision_view_shows_its_rule_version_gates_and_evaluations(world: World) -> None:
    decision = ruled(world)
    defined = signed_by_luis(world, "rule.defined", {"rule": GREEN_CI, "scope": "team"})
    key = node_key(world)
    gate = signed_by_luis(
        world, "gate.configured", gates.configure_data("close", [decision, defined], True, [key])
    )
    task = new_task(world, "Pay without stock")
    missing = {"rule": defined, "kind": "requires_evidence", "reason": "missing", "anchors": []}
    enforced = sorted([decision, defined])
    first = evaluated(
        world, gate, task, "failed", rule_versions=enforced,
        violations=[structural(decision), missing],
    )  # fmt: skip
    second = evaluated(world, gate, task, "passed", commit="c3", rule_versions=enforced)
    # One that did not enforce this decision's rule is not listed with it (0025, item 4).
    evaluated(world, gate, task, "passed", commit="c4", rule_versions=[defined])
    shown = decision_view(world, decision)
    assert shown["rule"] == RULE
    assert shown["rule_version"] == {
        "version": decision,
        "rule": RULE,
        "origin": "decision.proposed",
        "scope": world.initiative,
        "scope_title": "Phase 4",
        "in_force": True,
        "subject": "Payments stay out of inventory",
        "state": "signed",
    }
    listed = shown["gates"][gate]
    assert listed["point"] == "close" and listed["strict"] is True
    assert listed["rules"] == [decision, defined] and listed["evaluators"] == [key]
    assert listed["results"][task]["result"] == "passed"
    assert [e["id"] for e in listed["evaluations"]] == [second, first]  # latest first
    latest, earlier = listed["evaluations"]
    assert latest["violations"] == [] and latest["other_violations"] == 0
    # Only the violations of this decision's rule; the others are counted.
    assert earlier["violations"] == [structural(decision)]
    assert earlier["other_violations"] == 1
    assert earlier["target"] == task and earlier["target_key"] == task
    assert earlier["commit"] == "c2" and earlier["result"] == "failed"
    assert earlier["key"] == key and earlier["trusted"] is True
    assert earlier["actor"] == {"kind": "system", "node": "n_luis_mac", "source": "agatha"}
    assert isinstance(earlier["ms"], int) and "invalid" not in earlier
    assert listed["disputes"] == []
    assert shown["targets"] == {task: "Pay without stock"}
    assert shown["keys"] == {
        key: {"person": "p_luis", "node": "n_luis_mac", "active": True, "this_node": True}
    }


def test_a_decision_without_a_rule_has_no_rule_version(world: World) -> None:
    shown = decision_view(world, world.decision)
    assert shown["rule"] is None and shown["rule_version"] is None
    assert shown["gates"] == {} and shown["keys"] == {} and shown["targets"] == {}


def test_a_dispute_with_both_evaluations_and_what_resolved_it(world: World) -> None:
    decision = ruled(world)
    key = node_key(world)
    gate = signed_by_luis(
        world, "gate.configured", gates.configure_data("close", [decision], False, [key])
    )
    task = new_task(world)
    passed = evaluated(world, gate, task, "passed")
    failed = evaluated(world, gate, task, "failed", violations=[structural(decision)])
    [dispute] = decision_view(world, decision)["gates"][gate]["disputes"]
    assert dispute["gate"] == gate and dispute["target"] == task
    assert [(e["id"], e["result"]) for e in dispute["events"]] == sorted(
        [(passed, "passed"), (failed, "failed")]
    )
    assert all(e["trusted"] for e in dispute["events"])
    assert dispute["signals"] == [] and "resolved_by" not in dispute
    shown = task_view(world, task)
    assert shown["gate_results"][gate][task]["result"] == "disputed"
    assert shown["disputes"] == [dispute]
    assert shown["keys"][key]["node"] == "n_luis_mac"
    assert shown["evaluations"][failed]["violations"] == [structural(decision)]

    signal = system(
        world,
        "signal.raised",
        {"severity": 2, "reason": "gate evaluation disputed", "anchors": [],
         "evaluations": sorted([passed, failed])},
    )  # fmt: skip
    closing = evaluated(world, gate, task, "failed", commit="c3")
    # Older than the gate's last evaluations, the dispute keeps who signed it.
    for n in range(gates.RECENT):
        evaluated(world, gate, new_task(world, f"Other {n}"), "passed")
    shown = decision_view(world, decision)
    assert closing not in [e["id"] for e in shown["gates"][gate]["evaluations"]]
    [dispute] = shown["gates"][gate]["disputes"]
    assert dispute["resolved_by"]["id"] == closing
    assert shown["targets"][task] == "Task view"
    assert key in shown["keys"]
    [dispute] = task_view(world, task)["disputes"]
    assert dispute["signals"] == [{"id": signal, "state": "raised"}]
    assert dispute["resolved_by"]["id"] == closing
    assert dispute["resolved_by"]["trusted"] is True
    shown = task_view(world, task)
    assert shown["gate_results"][gate][task] == {"result": "failed", "evaluation": closing}
    assert list(shown["evaluations"]) == sorted([closing])


def test_the_inbox_shows_what_closes_a_dispute_and_the_rules_a_violation_names(
    world: World,
) -> None:
    decision = ruled(world)
    key = node_key(world)
    gate = signed_by_luis(
        world, "gate.configured", gates.configure_data("merge", [decision], False, [key])
    )
    task = new_task(world, "Pay without stock")
    other = new_task(world, "Ship stock")
    evaluated(world, gate, task, "passed")
    evaluated(world, gate, task, "failed")
    failed = evaluated(world, gate, other, "failed", violations=[structural(decision)])
    items = {(i["kind"], i.get("conflict")): i for i in world.inbox()}
    disputed = items[("conflict", "gate_disputed")]
    assert disputed["gate_doc"] == {
        "point": "merge",
        "rules": [decision],
        "strict": False,
        "evaluators": [key],
        "enforces": [decision],
    }
    assert disputed["target_title"] == "Pay without stock"
    assert disputed["keys"][key]["person"] == "p_luis"
    assert {(e["key"], e["trusted"]) for e in disputed["conflict_events"]} == {(key, True)}
    violation = items[("rule_violation", None)]
    assert violation["subject"] == failed
    assert violation["target_title"] == "Ship stock"
    assert violation["rule_docs"][decision]["subject"] == "Payments stay out of inventory"
    assert violation["rule_docs"][decision]["in_force"] is True


def test_a_forged_evaluation_on_a_strict_gate_is_flagged(world: World) -> None:
    decision = ruled(world)
    ci_key(world)
    gate = signed_by_luis(
        world, "gate.configured", gates.configure_data("merge", [decision], True, ["k_ci"])
    )
    pr = {"kind": "pr", "repo": REPO, "number": 7}
    with TeamNode(world.home, TEAM) as node:
        event, _ = node.emitter.emit(
            "gate.evaluated",
            node.emitter.system_actor("agatha"),
            {
                "gate": gate,
                "target": pr,
                "commit": "c1",
                "scanner_version": "s",
                "index_hash": "h",
                "rule_versions": [decision],
                "result": "passed",
                "violations": [],
            },
        )
    listed = decision_view(world, decision)["gates"][gate]
    [forged] = listed["evaluations"]
    assert forged["id"] == event["id"]
    assert forged["invalid"] == "untrusted_evaluator" and forged["trusted"] is False
    assert forged["target_key"] == f"pr:{REPO}#7"
    assert listed["results"] == {}
    holder = decision_view(world, decision)["keys"]["k_ci"]
    assert (holder["node"], holder["this_node"]) == ("n_ci", False)
