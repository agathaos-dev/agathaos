"""Projection vectors (spec/vectors/projection): every scenario through agatha_core."""

import random
from pathlib import Path
from typing import Any

import pytest
from agatha_core.projection import project
from agatha_core.queues import recompute, reproduces
from agatha_core.rules import evaluate
from agatha_core.store import SQLiteEventStore
from agatha_core.validate import Status
from testkit import VECTORS, load_vector

SCENARIOS = sorted(p.name for p in (VECTORS / "projection").glob("*.json"))


def matches(expect: Any, actual: Any, path: str = "$") -> list[str]:
    """Partial match: objects recursively, null = absent, anything else equal."""
    if isinstance(expect, dict):
        if not isinstance(actual, dict):
            return [f"{path}: expected an object, got {actual!r}"]
        problems: list[str] = []
        for key, value in expect.items():
            if value is None:
                if key in actual:
                    problems.append(f"{path}.{key}: expected absent, got {actual[key]!r}")
            elif key not in actual:
                problems.append(f"{path}.{key}: missing")
            else:
                problems += matches(value, actual[key], f"{path}.{key}")
        return problems
    if expect != actual:
        return [f"{path}: expected {expect!r}, got {actual!r}"]
    return []


def test_all_scenarios_exist() -> None:
    assert [Path(s).stem for s in SCENARIOS] == [
        "batch_signature",
        "ci_evidence_under_pr_tasks",
        "concurrent_queues",
        "concurrent_role_revocation",
        "decision_returns",
        "decision_rule_versions",
        "dispute_inputs",
        "dispute_resolved_by_trusted_evaluation",
        "evidence_merge_commit_and_cancelled_runs",
        "evidence_per_pr_and_workflow",
        "gate_follows_supersession",
        "gate_rule_versions",
        "invitation_batch",
        "key_ownership",
        "key_revoked_before_use",
        "multi_repo_task_closure",
        "node_key_registration",
        "organization_log",
        "pr_closed_without_merge",
        "project_replicas",
        "project_revocation_replicated",
        "proposal_dismissals",
        "proposal_lists",
        "queue_basis",
        "queue_confirmations",
        "rejection_conflict_superseded",
        "related_origin_recorded",
        "replaced_gate",
        "requires_evidence_rule",
        "retired_rule",
        "rules_on_alternatives",
        "session_summary_suppression",
        "squash_commit_two_tasks",
        "strict_gate_evaluators",
        "superseded_decision",
        "supersession_chain",
        "suppression_keeps_state",
        "task_briefs",
        "task_implements",
        "team_authority",
        "team_organization_set",
        "team_origins",
        "team_rp_ids",
        "threshold_new_counts",
        "threshold_rule",
        "tracker_task_updates",
    ]


@pytest.mark.parametrize("name", SCENARIOS)
def test_final_state(name: str) -> None:
    vector = load_vector(f"projection/{name}")
    state = project(vector["events"]).as_dict()
    assert matches(vector["expect"], state) == []


@pytest.mark.parametrize("name", SCENARIOS)
def test_checkpoints(name: str) -> None:
    vector = load_vector(f"projection/{name}")
    for checkpoint in vector["checkpoints"]:
        state = project(vector["events"], until=checkpoint["until"]).as_dict()
        assert matches(checkpoint["expect"], state) == [], checkpoint["until"]


@pytest.mark.parametrize("name", SCENARIOS)
def test_rule_evaluations(name: str) -> None:
    # Evidence rules of a gate on a target, against the final state (spec appendix A).
    vector = load_vector(f"projection/{name}")
    doc = project(vector["events"]).as_dict()
    for case in vector.get("evaluations", []):
        outcome = evaluate(
            doc, case["gate"], case["target"], case.get("scanned", []), case.get("evidence")
        )
        assert outcome == case["expect"], case["target"]


def test_evidence_rule_vectors_evaluate_something() -> None:
    cases = [
        case
        for name in SCENARIOS
        for case in load_vector(f"projection/{name}").get("evaluations", [])
    ]
    assert {c["expect"]["result"] for c in cases} == {"passed", "failed"}


@pytest.mark.parametrize("name", SCENARIOS)
def test_queue_reproductions(name: str) -> None:
    # A queue proposal's basis gives its order again (spec appendix A, "Queues").
    vector = load_vector(f"projection/{name}")
    for case in vector.get("reproductions", []):
        assert recompute(vector["events"], case["proposal"]) == case["tasks"]
        assert reproduces(vector["events"], case["proposal"]) is case["reproduced"]


def test_queue_reproduction_vectors_show_both_outcomes() -> None:
    cases = [
        case
        for name in SCENARIOS
        for case in load_vector(f"projection/{name}").get("reproductions", [])
    ]
    assert {c["reproduced"] for c in cases} == {True, False}


@pytest.mark.parametrize("name", SCENARIOS)
def test_through_the_store_in_any_arrival_order(name: str) -> None:
    vector = load_vector(f"projection/{name}")
    expected = project(vector["events"]).to_json()
    rng = random.Random(name)
    for _ in range(3):
        events = list(vector["events"])
        rng.shuffle(events)
        store = SQLiteEventStore()
        for event in events:
            store.append(event)
        assert [r.status for r in store.rows()] == [Status.VALID] * len(events)
        assert project(store.valid_events()).to_json() == expected
