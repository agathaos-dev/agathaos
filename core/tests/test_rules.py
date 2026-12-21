"""Rules and gates: rule versions in force, gate rules, evidence rules, disputes.

Spec section 8 ("Rules", "Gate evaluations") and appendix A ("Rules",
"Conflicts"); docs/specs/05-scanner-rules-gates.md. Readings left open:
docs/spec-questions/0018 to 0020.
"""

from typing import Any

import pytest
from agatha_core.projection import project
from agatha_core.rules import (
    close_commit,
    close_evaluations_due,
    close_rerun_commits,
    dispute_scope,
    dispute_signal,
    evaluate,
    evaluate_rule,
    gate_actions,
    gate_evaluations,
    rules_in_force,
    target_evidence,
    unsignaled_disputes,
)
from testkit import log_builder

API = "github.com/org/api"
PR = {"kind": "pr", "repo": API, "number": 7}
PR_KEY = f"pr:{API}#7"
NOT_DEPEND = {"kind": "must_not_depend", "from": "core/**", "to": "node/**"}
C2 = {"kind": "commit", "repo": API, "sha": "c2"}
GREEN_CI = {"kind": "requires_evidence", "evidence_kind": "ci", "result": "success"}
NO_ERRORS = {"kind": "threshold", "source": "semgrep", "metric": "error", "op": "<=", "value": 0}


def base() -> Any:
    log = log_builder.LogBuilder()
    log.create_team("p_luis")
    log.grant("p_luis", "p_luis", "decider")
    log.grant("p_luis", "p_luis", "dev")
    log.register_node_key("p_luis", "k_luis_mac")
    log.register_node_key("p_luis", "k_ci", node="n_ci")
    log.register_node_key("p_luis", "k_dev_box", node="n_dev_box")
    return log


def doc(log: Any, **kw: Any) -> dict[str, Any]:
    return project(log.events, **kw).as_dict()


def invalid(log: Any) -> dict[str, str]:
    return {e["event"]: e["reason"] for e in doc(log)["invalid_by_authority"]}


def initiative(log: Any) -> str:
    data = {"title": "Billing", "repos": [API], "priority": 1}
    return str(log.emit("initiative.created", log.person("p_luis"), data)["id"])


def task(log: Any, init: str) -> str:
    data = {"initiative": init, "title": "T"}
    return str(log.emit("task.created", log.person("p_luis"), data)["id"])


def propose(log: Any, rule: Any = None, scope: str = "team", **kw: Any) -> str:
    data: dict[str, Any] = {
        "subject": "Core stays independent",
        "alternatives": ["enforce", "allow"],
        "recommended": 0,
        "scope": scope,
        "anchors": [],
    }
    if rule is not None:
        data["rule"] = rule
    return str(log.emit("decision.proposed", log.agent("p_luis"), data, **kw)["id"])


def sign(log: Any, proposal: str, **kw: Any) -> str:
    data = {"proposal": proposal, "choice": 0}
    return str(log.emit("decision.signed", log.person("p_luis"), data, **kw)["id"])


def define(log: Any, rule: dict[str, Any], scope: str = "team") -> str:
    data = {"rule": rule, "scope": scope}
    return str(log.emit("rule.defined", log.person("p_luis"), data)["id"])


def gate(
    log: Any, rules: list[str], point: str = "merge", parents: Any = None, **extra: Any
) -> str:
    data = {"point": point, "rules": rules, "strict": False, **extra}
    return str(log.emit("gate.configured", log.person("p_luis"), data, parents=parents)["id"])


def evaluation(
    log: Any, gate_id: str, result: str, node: str = "n_ci", target: Any = PR, **extra: Any
) -> str:
    data = {
        "gate": gate_id,
        "target": target,
        "commit": "c1",
        "scanner_version": "0.1.0",
        "index_hash": "sha256:" + "4" * 64,
        "rule_versions": [],
        "result": result,
        "violations": [],
        **extra,
    }
    parents = data.pop("parents", None)
    actor = log.system(node, "agatha-scan")
    return str(log.emit("gate.evaluated", actor, data, parents=parents)["id"])


def commit(log: Any, sha: str, **links: Any) -> None:
    anchor = {"kind": "commit", "repo": API, "sha": sha}
    data = {"kind": "commit", "repo": API, "ref": sha, "anchors": [anchor], **links}
    log.emit("delivery.observed", log.system("n_ci", "git"), data)


def pr(log: Any, kind: str, commits: list[str], number: int = 7, **extra: Any) -> None:
    anchors = [{**PR, "number": number}] + [
        {"kind": "commit", "repo": API, "sha": c} for c in commits
    ]
    data = {"kind": kind, "repo": API, "ref": number, "anchors": anchors, **extra}
    log.emit("delivery.observed", log.system("n_ci", "github"), data)


def ci(
    log: Any, run: int, sha: str, result: str, workflow: str | None = None
) -> tuple[str, list[dict[str, Any]]]:
    refs: list[dict[str, Any]] = [
        {"kind": "ci", "provider": "github-actions", "run": run},
        {"kind": "commit", "repo": API, "sha": sha},
    ]
    data = {"kind": "ci", "result": result, "refs": refs, "repo": API, "ref": f"{run}/1"}
    if workflow is not None:
        data["workflow"] = workflow
    event = log.emit("evidence.recorded", log.system("n_ci", "github-actions"), data)
    return str(event["id"]), refs


def analysis(
    log: Any, sha: str, error: int, new: int = 0, source: str = "semgrep", **extra: Any
) -> tuple[str, list[dict[str, Any]]]:
    refs = [{"kind": "commit", "repo": API, "sha": sha}]
    data = {
        "kind": "analysis",
        "result": "completed",
        "refs": refs,
        "source": source,
        "counts": {"error": error, "warning": 2, "note": 0, "none": 0},
        "new": new,
        **extra,
    }
    return str(log.emit("evidence.recorded", log.system("n_ci", "sarif"), data)["id"]), refs


# -- rule versions and rules in force ---------------------------------------------


def test_a_decision_rule_is_in_force_while_its_decision_is_signed() -> None:
    log = base()
    init = initiative(log)
    original = propose(log, NOT_DEPEND, scope=init)
    proposed = doc(log)["rules"][original]
    assert proposed == {
        "rule": NOT_DEPEND,
        "scope": init,
        "origin": "decision.proposed",
        "in_force": False,
    }
    sign(log, original)
    assert doc(log)["rules"][original]["in_force"] is True
    stricter = {**NOT_DEPEND, "to": "**/node/**"}
    replacement = propose(log, stricter, scope=init)
    log.emit("decision.superseded", log.person("p_luis"), {"original": original, "by": replacement})
    pending = doc(log)["rules"]
    # The original stays in force until its replacement is signed (spec section 5).
    assert (pending[original]["in_force"], pending[replacement]["in_force"]) == (True, False)
    sign(log, replacement)
    rules = doc(log)["rules"]
    assert (rules[original]["in_force"], rules[replacement]["in_force"]) == (False, True)
    assert rules[replacement]["rule"] == stricter


def test_a_defined_rule_is_in_force_from_its_definition() -> None:
    log = base()
    defined = define(log, GREEN_CI)
    assert doc(log)["rules"][defined] == {
        "rule": GREEN_CI,
        "scope": "team",
        "origin": "rule.defined",
        "in_force": True,
    }


def test_rejected_conflicted_and_ruleless_decisions_enforce_nothing() -> None:
    log = base()
    rejected = propose(log, NOT_DEPEND)
    log.emit("decision.rejected", log.person("p_luis"), {"proposal": rejected})
    conflicted = propose(log, GREEN_CI)
    branch = log.heads()
    sign(log, conflicted, parents=branch)
    log.emit("decision.rejected", log.person("p_luis"), {"proposal": conflicted}, parents=branch)
    ruleless = propose(log)
    sign(log, ruleless)
    state = doc(log)
    assert state["decisions"][conflicted]["state"] == "conflicted"
    assert state["rules"][rejected]["in_force"] is False
    assert state["rules"][conflicted]["in_force"] is False
    assert ruleless not in state["rules"]


def test_gate_rules_are_rule_versions_in_its_causal_history() -> None:
    log = base()
    defined = define(log, GREEN_CI)
    carried = propose(log, NOT_DEPEND)
    ruleless = propose(log)
    good = gate(log, [carried, defined])
    branch = log.heads()
    concurrent = define(log, NO_ERRORS)
    no_rule = gate(log, [ruleless])
    unknown = gate(log, ["sha256:" + "9" * 64])
    log.emit(
        "gate.configured",
        log.person("p_luis"),
        {"point": "merge", "rules": [concurrent], "strict": False},
        parents=branch,
    )
    not_seen = log.events[-1]["id"]
    state = doc(log)
    assert state["gates"][good]["rules"] == [carried, defined]
    assert invalid(log) == {
        no_rule: "reference_unknown",
        unknown: "reference_unknown",
        not_seen: "reference_unknown",
    }


def test_a_gate_enforces_the_versions_it_lists_that_are_in_force() -> None:
    log = base()
    defined = define(log, GREEN_CI)
    carried = propose(log, NOT_DEPEND)
    unsigned = propose(log, NO_ERRORS)
    g = gate(log, [unsigned, defined, carried])
    assert rules_in_force(doc(log), g) == {defined: GREEN_CI}
    sign(log, carried)
    assert list(rules_in_force(doc(log), g)) == sorted([defined, carried])


# -- rules on alternatives, conflicts, retirement, supersession (spec questions 0018, 0026) --

LAYERS = {"kind": "layers", "order": ["web/**", "node/**", "core/**"]}


def propose_alternatives(log: Any, alternatives: list[Any], **kw: Any) -> str:
    data = {
        "subject": "How strict is core",
        "alternatives": alternatives,
        "recommended": 0,
        "scope": "team",
        "anchors": [],
    }
    return str(log.emit("decision.proposed", log.agent("p_luis"), data, **kw)["id"])


def sign_choice(log: Any, proposal: str, choice: Any, **kw: Any) -> str:
    data = {"proposal": proposal, "choice": choice}
    return str(log.emit("decision.signed", log.person("p_luis"), data, **kw)["id"])


def supersede(log: Any, original: str, by: str) -> None:
    log.emit("decision.superseded", log.person("p_luis"), {"original": original, "by": by})


ALTERNATIVES = [
    {"id": "strict", "title": "Core depends on nothing of the node", "rule": NOT_DEPEND},
    {"id": "layers", "title": "Layers", "rule": LAYERS},
    {"id": "none", "title": "No rule"},
]


def test_the_signed_alternatives_rule_is_in_force() -> None:
    # Spec question 0026, item 1 (option B): each alternative may carry a rule.
    log = base()
    chosen = propose_alternatives(log, ALTERNATIVES)
    assert doc(log)["rules"][chosen] == {
        "scope": "team",
        "origin": "decision.proposed",
        "in_force": False,
    }
    g = gate(log, [chosen])
    sign_choice(log, chosen, "layers")
    state = doc(log)
    assert state["rules"][chosen] == {
        "rule": LAYERS,
        "scope": "team",
        "origin": "decision.proposed",
        "in_force": True,
    }
    assert rules_in_force(state, g) == {chosen: LAYERS}
    by_index = propose_alternatives(log, ALTERNATIVES)
    sign_choice(log, by_index, 0)
    assert doc(log)["rules"][by_index]["rule"] == NOT_DEPEND
    declined = propose_alternatives(log, ALTERNATIVES)
    sign_choice(log, declined, "none")
    assert doc(log)["rules"][declined] == {
        "scope": "team",
        "origin": "decision.proposed",
        "in_force": False,
    }


def test_a_superseded_alternative_shows_its_rule_out_of_force() -> None:
    log = base()
    original = propose_alternatives(log, ALTERNATIVES)
    sign_choice(log, original, "strict")
    replacement = propose_alternatives(log, ALTERNATIVES)
    supersede(log, original, replacement)
    sign_choice(log, replacement, "layers")
    rules = doc(log)["rules"]
    assert (rules[original]["rule"], rules[original]["in_force"]) == (NOT_DEPEND, False)
    assert (rules[replacement]["rule"], rules[replacement]["in_force"]) == (LAYERS, True)


def test_a_rule_stays_in_force_while_conflicted_between_signatures() -> None:
    # Spec question 0018, item 1: signatures only; a rejection takes it out of force.
    log = base()
    same = propose(log, NOT_DEPEND)
    branch = log.heads()
    sign(log, same, parents=branch)
    sign_choice(log, same, 1, parents=branch)
    state = doc(log)
    assert state["decisions"][same]["state"] == "conflicted"
    assert state["rules"][same]["in_force"] is True


def test_concurrent_signatures_enforce_a_rule_only_when_they_agree_on_it() -> None:
    log = base()
    twice = [*ALTERNATIVES, {"id": "strict again", "title": "Again", "rule": NOT_DEPEND}]
    agree = propose_alternatives(log, twice)
    disagree = propose_alternatives(log, ALTERNATIVES)
    ruleless = propose_alternatives(log, ALTERNATIVES)
    branch = log.heads()
    for decision, choices in (
        (agree, ("strict", "strict again")),
        (disagree, ("strict", "layers")),
        (ruleless, ("strict", "none")),
    ):
        for choice in choices:
            sign_choice(log, decision, choice, parents=branch)
    rules = doc(log)["rules"]
    assert (rules[agree]["rule"], rules[agree]["in_force"]) == (NOT_DEPEND, True)
    for decision in (disagree, ruleless):
        assert rules[decision] == {
            "scope": "team",
            "origin": "decision.proposed",
            "in_force": False,
        }
    # A supersession resolves the conflict; the choice of the last signature then decides.
    replacement = propose_alternatives(log, ALTERNATIVES)
    supersede(log, disagree, replacement)
    state = doc(log)
    assert state["decisions"][disagree]["state"] == "signed"
    assert state["rules"][disagree]["in_force"] is True
    assert state["rules"][disagree]["rule"] in (NOT_DEPEND, LAYERS)


def test_a_retired_rule_is_out_of_force_for_good() -> None:
    # Spec question 0018, item 2: `rule.retired`, by an admin of the rule's scope.
    log = base()
    defined = define(log, GREEN_CI)
    g = gate(log, [defined])
    retired = log.emit("rule.retired", log.person("p_luis"), {"rule": defined})["id"]
    again = log.emit("rule.retired", log.person("p_luis"), {"rule": defined})["id"]
    decision = propose(log, NOT_DEPEND)
    not_a_definition = log.emit("rule.retired", log.person("p_luis"), {"rule": decision})["id"]
    state = doc(log)
    assert state["rules"][defined] == {
        "rule": GREEN_CI,
        "scope": "team",
        "origin": "rule.defined",
        "in_force": False,
        "retired_by": retired,
    }
    assert rules_in_force(state, g) == {}
    assert invalid(log) == {again: "already_retired", not_a_definition: "reference_unknown"}


def test_only_an_admin_of_the_rules_scope_retires_it() -> None:
    log = base()
    log.onboard("p_luis", "p_ana", ["decider"])
    defined = define(log, GREEN_CI)
    by_ana = log.emit("rule.retired", log.person("p_ana"), {"rule": defined})["id"]
    assert invalid(log) == {by_ana: "role_missing"}
    assert doc(log)["rules"][defined]["in_force"] is True


def test_a_gate_follows_the_supersession_chain_of_a_decision_it_lists() -> None:
    # Spec question 0018, item 3: the replacement's rule; none when it carries none.
    log = base()
    first = propose(log, NOT_DEPEND)
    sign(log, first)
    g = gate(log, [first])
    second = propose_alternatives(log, ALTERNATIVES)
    supersede(log, first, second)
    assert rules_in_force(doc(log), g) == {first: NOT_DEPEND}  # until `second` is signed
    sign_choice(log, second, "layers")
    state = doc(log)
    assert state["gates"][g]["enforces"] == [second]
    assert evaluate(state, g, PR)["rule_versions"] == [second]
    third = propose(log)
    supersede(log, second, third)
    sign(log, third)
    assert doc(log)["gates"][g]["enforces"] == []


def test_a_replaced_gate_counts_at_no_point() -> None:
    # Spec question 0018, item 4: `gate.configured.replaces`.
    log = base()
    t = task(log, initiative(log))
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})
    commit(log, "c1", session=session["id"])
    pr(log, "pr_opened", ["c1"])
    pr(log, "pr_merged", ["c1", "m1"], merge_commit="m1")
    stale = gate(log, [], point="close", evaluators=["k_ci"])
    evaluation(log, stale, "failed", target=t)
    evaluation(log, stale, "passed", target=t, node="n_dev_box")
    assert doc(log)["tasks"][t]["state"] == "in_review"
    assert unsignaled_disputes(doc(log))
    fresh = gate(log, [], point="close", replaces=stale)
    other = gate(log, [], point="merge", replaces=stale)
    unknown = gate(log, [], replaces="sha256:" + "9" * 64)
    state = doc(log)
    assert state["gates"][stale]["replaced_by"] == [fresh, other]
    assert state["gates"][fresh]["replaces"] == stale
    assert invalid(log) == {unknown: "reference_unknown"}
    # The new close gate has no passing evaluation yet; the stale one no longer blocks.
    assert state["tasks"][t]["state"] == "in_review"
    assert unsignaled_disputes(state) == []
    assert all(item.get("gate") != stale for item in state["inbox"])
    assert all(item.get("subject") != stale for item in state["inbox"])
    evaluation(log, fresh, "passed", target=t)
    assert doc(log)["tasks"][t]["state"] == "done"


def test_gate_evaluators_are_node_keys_registered_for_a_node() -> None:
    # Spec question 0025, item 3.
    log = base()
    branch = log.heads()
    log.register_node_key("p_luis", "k_late", node="n_late")
    trusted = gate(log, [], evaluators=["k_ci", "k_late"])
    unregistered = gate(log, [], evaluators=["k_ci", "k_nobody"])
    presence = gate(log, [], evaluators=["k_luis_passkey"])
    no_node = gate(log, [], evaluators=["k_luis_mac"])
    concurrent = gate(log, [], evaluators=["k_late"], parents=branch)
    assert doc(log)["gates"][trusted]["evaluators"] == ["k_ci", "k_late"]
    assert invalid(log) == {
        unregistered: "reference_unknown",
        presence: "reference_unknown",
        no_node: "reference_unknown",
        concurrent: "reference_unknown",
    }


# -- evidence of a target ------------------------------------------------------------


def test_prs_carry_their_tasks_and_the_evidence_on_their_commits() -> None:
    log = base()
    t = task(log, initiative(log))
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})
    commit(log, "c1", session=session["id"])
    pr(log, "pr_opened", ["c1"])
    on_c1, refs = ci(log, 11, "c1", "success")
    ci(log, 12, "c9", "success")
    state = doc(log)
    assert state["prs"][PR_KEY] == {
        "repo": API,
        "number": 7,
        "state": "open",
        "tasks": [t],
        "commits": [{"repo": API, "sha": "c1"}],
        "evidence": [on_c1],
    }
    assert state["tasks"][t]["prs"] == [{"repo": API, "number": 7, "state": "open"}]
    assert state["evidence"][on_c1]["anchors"] == refs
    assert target_evidence(state, PR) == [on_c1]
    assert target_evidence(state, t) == [on_c1]
    assert target_evidence(state, {**PR, "number": 8}) == []
    with pytest.raises(KeyError):
        target_evidence(state, "sha256:" + "0" * 64)


def test_analysis_evidence_shows_its_source_counts_and_new_issues() -> None:
    log = base()
    found, refs = analysis(log, "c1", error=1, new=1)
    assert doc(log)["evidence"][found] == {
        "kind": "analysis",
        "result": "completed",
        "anchors": refs,
        "source": "semgrep",
        "counts": {"error": 1, "warning": 2, "note": 0, "none": 0},
        "new": 1,
    }
    fresh = {"error": 1, "warning": 0, "note": 0, "none": 0}
    found, _ = analysis(log, "c1", error=1, new=1, new_counts=fresh, repo=API)
    assert doc(log)["evidence"][found]["new_counts"] == fresh
    assert doc(log)["evidence"][found]["repo"] == API


def test_ci_evidence_shows_its_repo_and_workflow() -> None:
    log = base()
    named, refs = ci(log, 1, "c1", "success", workflow="CI")
    unnamed, _ = ci(log, 2, "c1", "success")
    state = doc(log)
    assert state["evidence"][named] == {
        "kind": "ci",
        "result": "success",
        "anchors": refs,
        "repo": API,
        "workflow": "CI",
    }
    assert "workflow" not in state["evidence"][unnamed]


# -- evidence rules --------------------------------------------------------------------


def pr_with_evidence(log: Any) -> None:
    pr(log, "pr_opened", ["c1", "c2"])


def test_requires_evidence_reads_the_latest_evidence_of_its_kind() -> None:
    log = base()
    pr_with_evidence(log)
    assert evaluate_rule(doc(log), "v1", GREEN_CI, PR) == [
        {"rule": "v1", "kind": "requires_evidence", "reason": "missing", "anchors": [PR]}
    ]
    ci(log, 1, "c1", "success")
    assert evaluate_rule(doc(log), "v1", GREEN_CI, PR) == []
    failed, refs = ci(log, 2, "c2", "failure")
    log.emit(
        "evidence.recorded",
        log.agent("p_luis"),
        {"kind": "tests", "result": "passed", "refs": [C2]},
    )
    assert evaluate_rule(doc(log), "v1", GREEN_CI, PR) == [
        {
            "rule": "v1",
            "kind": "requires_evidence",
            "reason": "result",
            "evidence": failed,
            "found": "failure",
            "anchors": refs,
        }
    ]


def test_threshold_compares_the_latest_analysis_of_its_source() -> None:
    log = base()
    pr_with_evidence(log)
    assert evaluate_rule(doc(log), "v2", NO_ERRORS, PR) == [
        {"rule": "v2", "kind": "threshold", "reason": "missing", "anchors": [PR]}
    ]
    analysis(log, "c1", error=0)
    assert evaluate_rule(doc(log), "v2", NO_ERRORS, PR) == []
    worse, refs = analysis(log, "c2", error=3, new=2)
    analysis(log, "c2", error=0, source="codeql")
    assert evaluate_rule(doc(log), "v2", NO_ERRORS, PR) == [
        {
            "rule": "v2",
            "kind": "threshold",
            "reason": "threshold",
            "evidence": worse,
            "found": 3,
            "anchors": refs,
        }
    ]
    no_new = {**NO_ERRORS, "metric": "new", "op": "<", "value": 3}
    assert evaluate_rule(doc(log), "v2", no_new, PR) == []
    for op, holds in (("<", False), ("==", True), ("!=", False), (">=", True), (">", False)):
        rule = {**NO_ERRORS, "metric": "new", "op": op, "value": 2}
        assert (evaluate_rule(doc(log), "v2", rule, PR) == []) is holds, op


def test_threshold_without_the_metric_in_the_latest_analysis_is_missing() -> None:
    log = base()
    pr_with_evidence(log)
    data = {"kind": "analysis", "result": "completed", "source": "semgrep", "refs": [C2]}
    bare = str(log.emit("evidence.recorded", log.system("n_ci", "sarif"), data)["id"])
    assert evaluate_rule(doc(log), "v2", NO_ERRORS, PR) == [
        {"rule": "v2", "kind": "threshold", "reason": "missing", "evidence": bare, "anchors": [C2]}
    ]


def test_threshold_reads_new_results_by_level() -> None:
    # `new.<level>` reads `new_counts` (spec question 0019, item 6; decision 0104).
    log = base()
    pr_with_evidence(log)
    no_new_errors = {**NO_ERRORS, "metric": "new.error", "op": "==", "value": 0}
    plain, refs = analysis(log, "c1", error=3, new=1)
    assert evaluate_rule(doc(log), "v2", no_new_errors, PR) == [
        {"rule": "v2", "kind": "threshold", "reason": "missing", "evidence": plain, "anchors": refs}
    ]
    fresh = {"error": 0, "warning": 1, "note": 0, "none": 0}
    analysis(log, "c2", error=3, new=1, new_counts=fresh)
    assert evaluate_rule(doc(log), "v2", no_new_errors, PR) == []
    fresh = {"error": 2, "warning": 0, "note": 0, "none": 0}
    worse, refs = analysis(log, "c2", error=3, new=2, new_counts=fresh)
    assert evaluate_rule(doc(log), "v2", no_new_errors, PR) == [
        {
            "rule": "v2",
            "kind": "threshold",
            "reason": "threshold",
            "evidence": worse,
            "found": 2,
            "anchors": refs,
        }
    ]


def test_requires_evidence_reads_the_latest_of_each_workflow() -> None:
    # Spec question 0019, item 3, and 0026, item 3 (decision 0103).
    log = base()
    pr_with_evidence(log)
    ci(log, 1, "c1", "failure", workflow="CI")
    green, _ = ci(log, 2, "c2", "success", workflow="CI")
    cla, _ = ci(log, 3, "c2", "success", workflow="CLA")
    g = gate(log, [define(log, GREEN_CI)])
    assert evaluate(doc(log), g, PR)["evidence"] == sorted([green, cla])
    red, refs = ci(log, 4, "c1", "failure", workflow="Agatha gate")
    unnamed, _ = ci(log, 5, "c2", "success")  # without a workflow: a group of its own
    state = doc(log)
    assert evaluate_rule(state, "v1", GREEN_CI, PR) == [
        {
            "rule": "v1",
            "kind": "requires_evidence",
            "reason": "result",
            "evidence": red,
            "found": "failure",
            "anchors": refs,
        }
    ]
    assert evaluate(state, g, PR)["evidence"] == sorted([green, cla, red, unnamed])
    # A workflow named by the rule narrows it to that workflow's latest evidence.
    assert evaluate_rule(state, "v1", {**GREEN_CI, "workflow": "CI"}, PR) == []
    assert evaluate_rule(state, "v1", {**GREEN_CI, "workflow": "Lint"}, PR) == [
        {"rule": "v1", "kind": "requires_evidence", "reason": "missing", "anchors": [PR]}
    ]
    narrowed = gate(log, [define(log, {**GREEN_CI, "workflow": "CI"})])
    assert evaluate(doc(log), narrowed, PR)["evidence"] == [green]


def test_requires_evidence_does_not_read_cancelled_runs() -> None:
    # Spec question 0032, item 2 (b): Agatha decision e7e7714b, decision 0120.
    log = base()
    pr_with_evidence(log)
    green, _ = ci(log, 1, "c2", "success", workflow="CI")
    ci(log, 2, "c2", "cancelled", workflow="CI")  # cancelled by hand, after the green run
    ci(log, 3, "c1", "cancelled", workflow="CLA")  # the only run of its workflow
    g = gate(log, [define(log, GREEN_CI)])
    state = doc(log)
    found = evaluate(state, g, PR)
    assert (found["evidence"], found["result"], found["violations"]) == ([green], "passed", [])
    # A rule naming the workflow whose runs were all cancelled finds none.
    assert evaluate_rule(state, "v1", {**GREEN_CI, "workflow": "CLA"}, PR) == [
        {"rule": "v1", "kind": "requires_evidence", "reason": "missing", "anchors": [PR]}
    ]
    # Another conclusion still fails, and a later run of the workflow is read again.
    red, refs = ci(log, 4, "c2", "timed_out", workflow="CI")
    assert evaluate_rule(doc(log), "v1", GREEN_CI, PR) == [
        {
            "rule": "v1",
            "kind": "requires_evidence",
            "reason": "result",
            "evidence": red,
            "found": "timed_out",
            "anchors": refs,
        }
    ]


def test_on_a_task_the_rule_holds_on_each_of_its_prs_that_count() -> None:
    # Spec question 0019, item 2 (decision 0103).
    log = base()
    t = task(log, initiative(log))
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})
    for sha in ("c1", "c3", "c5"):
        commit(log, sha, session=session["id"])
    for number, sha in ((7, "c1"), (8, "c3"), (9, "c5")):
        pr(log, "pr_opened", [sha], number=number)
    pr(log, "pr_closed", [], number=9)  # closed without merge: does not count
    other = {**PR, "number": 8}
    rule = define(log, GREEN_CI)
    g = gate(log, [rule], point="close")
    state = doc(log)
    assert target_evidence(state, t) == []
    assert evaluate_rule(state, rule, GREEN_CI, t) == [
        {"rule": rule, "kind": "requires_evidence", "reason": "missing", "anchors": [PR]},
        {"rule": rule, "kind": "requires_evidence", "reason": "missing", "anchors": [other]},
    ]
    red, refs = ci(log, 1, "c3", "failure", workflow="CI")
    first, _ = ci(log, 2, "c1", "success", workflow="CI")
    ci(log, 3, "c5", "failure", workflow="CI")
    # Read as a whole, the task's latest CI evidence is green; its PR 8 is red.
    assert evaluate(doc(log), g, t) == {
        "rule_versions": [rule],
        "evidence": sorted([red, first]),
        "result": "failed",
        "violations": [
            {
                "rule": rule,
                "kind": "requires_evidence",
                "reason": "result",
                "evidence": red,
                "found": "failure",
                "anchors": refs,
            }
        ],
    }
    # Evidence recorded on the task alone is not read: an agent's claim is no CI run.
    claim = {"kind": "ci", "result": "success", "refs": [], "session": session["id"]}
    log.emit("evidence.recorded", log.agent("p_luis"), claim)
    green, _ = ci(log, 4, "c3", "success", workflow="CI")
    state = doc(log)
    assert evaluate(state, g, t)["evidence"] == sorted([first, green])
    assert evaluate(state, g, t)["result"] == "passed"
    assert target_evidence(state, t) == [red, first, green]
    # A re-run reads the evidence its evaluation listed, on each PR.
    assert evaluate(state, g, t, evidence=[first])["violations"] == [
        {"rule": rule, "kind": "requires_evidence", "reason": "missing", "anchors": [other]}
    ]


def test_a_task_without_a_pr_that_counts_has_no_evidence_to_read() -> None:
    log = base()
    t = task(log, initiative(log))
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})
    claim = {"kind": "ci", "result": "success", "refs": [], "session": session["id"]}
    log.emit("evidence.recorded", log.agent("p_luis"), claim)
    for rule in (GREEN_CI, NO_ERRORS):
        assert evaluate_rule(doc(log), "v1", rule, t) == [
            {"rule": "v1", "kind": rule["kind"], "reason": "missing", "anchors": []}
        ]


def test_two_prs_sharing_a_commit_give_one_violation_per_evidence() -> None:
    log = base()
    t = task(log, initiative(log))
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})
    commit(log, "c1", session=session["id"])
    pr(log, "pr_opened", ["c1"])
    pr(log, "pr_opened", ["c1", "c2"], number=8)  # stacked on PR 7
    red, refs = ci(log, 1, "c1", "failure", workflow="CI")
    assert evaluate_rule(doc(log), "v1", GREEN_CI, t) == [
        {
            "rule": "v1",
            "kind": "requires_evidence",
            "reason": "result",
            "evidence": red,
            "found": "failure",
            "anchors": refs,
        }
    ]


@pytest.mark.parametrize(
    "rule",
    [
        {"kind": "requires_evidence", "evidence_kind": "ci"},
        {"kind": "requires_evidence", "evidence_kind": "lint", "result": "passed"},
        {**NO_ERRORS, "op": "~"},
        {**NO_ERRORS, "op": ["<"]},
        {**NO_ERRORS, "metric": {"counts": "error"}},
        {**NO_ERRORS, "metric": "coverage"},
        {**NO_ERRORS, "metric": "new.info"},
        {**GREEN_CI, "workflow": ""},
        {**GREEN_CI, "workflow": 7},
        {**NO_ERRORS, "value": True},
        {**NO_ERRORS, "value": "0"},
        {**NO_ERRORS, "source": ""},
        {"from": "a/**"},
    ],
)
def test_a_malformed_rule_fails_as_invalid(rule: dict[str, Any]) -> None:
    # Checked on receipt since decision 0099; an event stored before may carry one.
    log = base()
    pr_with_evidence(log)
    ci(log, 1, "c1", "success")
    analysis(log, "c1", error=0)
    violation = {"rule": "v3", "reason": "invalid_rule", "anchors": []}
    if "kind" in rule:
        violation["kind"] = rule["kind"]
    assert evaluate_rule(doc(log), "v3", rule, PR) == [violation]


def test_an_unknown_kind_fails_as_unknown() -> None:
    # Spec question 0018, item 5: valid on receipt, reported by the gates enforcing it.
    log = base()
    pr_with_evidence(log)
    rule = {"kind": "no_such_kind", "anything": 1}
    assert evaluate_rule(doc(log), "v3", rule, PR) == [
        {"rule": "v3", "kind": "no_such_kind", "reason": "unknown_kind", "anchors": []}
    ]


def test_scanned_rules_are_left_to_the_scanner() -> None:
    log = base()
    with pytest.raises(ValueError, match="agatha-scan"):
        evaluate_rule(doc(log), "v4", NOT_DEPEND, PR)


def test_evaluate_a_gate_on_a_target() -> None:
    log = base()
    defined = define(log, GREEN_CI)
    carried = propose(log, NOT_DEPEND)
    sign(log, carried)
    threshold = define(log, NO_ERRORS)
    g = gate(log, [carried, defined, threshold])
    pr_with_evidence(log)
    green, _ = ci(log, 1, "c1", "success")
    clean, _ = analysis(log, "c1", error=0)
    versions = sorted([carried, defined, threshold])
    assert evaluate(doc(log), g, PR) == {
        "rule_versions": versions,
        "evidence": sorted([green, clean]),
        "result": "passed",
        "violations": [],
    }
    scanned = [{"rule": carried, "kind": "must_not_depend", "anchors": [{"kind": "file"}]}]
    failed, refs = ci(log, 2, "c2", "failure")
    outcome = evaluate(doc(log), g, PR, scanned)
    assert outcome["result"] == "failed"
    assert outcome["rule_versions"] == versions
    assert outcome["evidence"] == sorted([failed, clean])
    assert sorted(v["rule"] for v in outcome["violations"]) == sorted([carried, defined])
    assert {
        "rule": defined,
        "kind": "requires_evidence",
        "reason": "result",
        "evidence": failed,
        "found": "failure",
        "anchors": refs,
    } in outcome["violations"]
    # Deterministic: the same State and inputs give the same evaluation.
    assert evaluate(doc(log), g, PR, list(reversed(scanned))) == outcome
    # A re-run reads the evidence the evaluation it repeats listed (decision 0100).
    again = evaluate(doc(log), g, PR, scanned, evidence=[green, clean])
    assert again["evidence"] == sorted([green, clean])
    assert [v["rule"] for v in again["violations"]] == [carried]
    nothing = evaluate(doc(log), g, PR, evidence=[])
    assert nothing["evidence"] == []
    assert {v["reason"] for v in nothing["violations"]} == {"missing"}


# -- disputes ---------------------------------------------------------------------------


def test_a_forged_evaluation_is_disputed_until_a_later_trusted_evaluation() -> None:
    log = base()
    g = gate(log, [], evaluators=["k_ci"])
    forged = evaluation(log, g, "passed", node="n_dev_box")
    reverified = evaluation(log, g, "failed")
    state = doc(log)
    assert state["gate_results"][g][PR_KEY]["result"] == "disputed"
    dispute = {
        "kind": "gate_disputed",
        "subject": g,
        "target": PR_KEY,
        "events": sorted([forged, reverified]),
        "signals": [],
    }
    # The re-evaluation that finds the dispute does not resolve it.
    assert state["conflicts"] == [dispute]
    assert unsignaled_disputes(state) == [dispute]
    signal = str(
        log.emit(
            "signal.raised",
            log.system("n_ci", "agatha-scan"),
            {
                "severity": 2,
                "reason": "gate evaluation disputed",
                "anchors": [PR],
                "evaluations": dispute["events"],
            },
        )["id"]
    )
    state = doc(log)
    assert state["signals"][signal]["evaluations"] == dispute["events"]
    assert state["conflicts"] == [{**dispute, "signals": [signal]}]
    assert unsignaled_disputes(state) == []
    # An untrusted evaluation, even a later one, does not resolve it.
    evaluation(log, g, "failed", node="n_dev_box", commit="c2")
    assert doc(log)["gate_results"][g][PR_KEY]["result"] == "disputed"
    closing = evaluation(log, g, "failed", commit="c3")
    state = doc(log)
    assert state["conflicts"] == [{**dispute, "signals": [signal], "resolved_by": closing}]
    assert state["gate_results"][g][PR_KEY] == {"result": "failed", "evaluation": closing}
    assert unsignaled_disputes(state) == []


def test_a_trusted_rerun_of_the_same_inputs_resolves_and_a_new_contradiction_reopens() -> None:
    log = base()
    g = gate(log, [], evaluators=["k_ci"])
    first = evaluation(log, g, "passed")
    second = evaluation(log, g, "failed")
    rerun = evaluation(log, g, "failed")
    state = doc(log)
    assert state["conflicts"][0]["events"] == sorted([first, second, rerun])
    assert state["conflicts"][0]["resolved_by"] == rerun
    assert state["gate_results"][g][PR_KEY]["result"] == "failed"
    evaluation(log, g, "passed", node="n_dev_box")
    state = doc(log)
    assert "resolved_by" not in state["conflicts"][0]
    assert state["gate_results"][g][PR_KEY]["result"] == "disputed"


def test_a_concurrent_trusted_evaluation_does_not_resolve() -> None:
    log = base()
    g = gate(log, [], evaluators=["k_ci"])
    branch = log.heads()
    passed = evaluation(log, g, "passed", parents=branch)
    failed = evaluation(log, g, "failed", node="n_dev_box", parents=branch)
    concurrent = evaluation(log, g, "passed", commit="c2", parents=[passed])
    state = doc(log)
    assert state["conflicts"][0]["events"] == sorted([passed, failed])
    assert "resolved_by" not in state["conflicts"][0]
    assert state["gate_results"][g][PR_KEY] == {"result": "disputed", "evaluation": concurrent}


def test_a_gate_without_evaluators_keeps_its_disputes_open() -> None:
    log = base()
    g = gate(log, [])
    evaluation(log, g, "passed")
    evaluation(log, g, "failed")
    evaluation(log, g, "failed", commit="c2")
    state = doc(log)
    assert "resolved_by" not in state["conflicts"][0]
    assert state["gate_results"][g][PR_KEY]["result"] == "disputed"


def test_a_signal_names_gate_evaluations_in_its_causal_history() -> None:
    log = base()
    g = gate(log, [])
    branch = log.heads()
    seen = evaluation(log, g, "passed")
    later = evaluation(log, g, "passed", commit="c2", parents=branch)
    data = {"severity": 2, "reason": "disputed", "anchors": []}
    actor = log.system("n_ci", "agatha-scan")
    not_seen = log.emit("signal.raised", actor, {**data, "evaluations": [later]}, parents=[seen])
    not_evaluation = log.emit("signal.raised", actor, {**data, "evaluations": [g]})
    good = log.emit("signal.raised", actor, {**data, "evaluations": [seen, later]})
    assert invalid(log) == {
        not_seen["id"]: "reference_unknown",
        not_evaluation["id"]: "reference_unknown",
    }
    assert doc(log)["signals"][good["id"]]["evaluations"] == [seen, later]


def test_disputes_compare_inputs_without_scanner_version_or_index_hash() -> None:
    # Spec question 0020, item 1, and 0021, item 1a (decision 0101).
    log = base()
    g = gate(log, [], evaluators=["k_ci"])
    honest = evaluation(log, g, "passed", base="b1")
    forged = evaluation(
        log, g, "failed", node="n_dev_box", base="b1", index_hash="sha256:" + "5" * 64
    )
    evaluation(log, g, "failed", node="n_dev_box", base="b2", commit="c9")
    other_base = evaluation(log, g, "failed", node="n_dev_box", base="b3")
    unknown_base = evaluation(log, g, "failed", node="n_dev_box")
    state = doc(log)
    [dispute] = state["conflicts"]
    assert dispute["events"] == sorted([honest, forged])
    assert other_base not in dispute["events"] and unknown_base not in dispute["events"]
    # Only the evaluator's evaluations set the gate's results (0020, item 2).
    assert state["gate_results"][g][PR_KEY] == {"result": "disputed", "evaluation": honest}


def test_two_evaluations_agree_when_result_and_violations_are_equal() -> None:
    log = base()
    g = gate(log, [])
    one = [{"rule": "sha256:" + "1" * 64, "anchors": [{"kind": "file", "path": "a.py"}]}]
    other = [{"rule": "sha256:" + "1" * 64, "anchors": [{"kind": "file", "path": "b.py"}]}]
    first = evaluation(log, g, "failed", violations=one)
    evaluation(log, g, "failed", violations=one)
    assert doc(log)["conflicts"] == []
    second = evaluation(log, g, "failed", violations=other)
    [dispute] = doc(log)["conflicts"]
    assert first in dispute["events"] and second in dispute["events"]


def test_evaluations_that_read_other_evidence_are_not_disputed() -> None:
    # Agatha decision 51739b28, alternative 0 (spec question 0024, item 1).
    log = base()
    t = task(log, initiative(log))
    rule = define(log, GREEN_CI)
    g = gate(log, [rule], point="close", evaluators=["k_ci"])
    inputs: dict[str, Any] = {"target": t, "rule_versions": [rule], "scanner_version": "none"}
    missing = [{"rule": rule, "kind": "requires_evidence", "reason": "missing", "anchors": []}]
    evaluation(log, g, "failed", evidence=[], violations=missing, **inputs)
    data = {"kind": "ci", "result": "success", "refs": [], "task": t}
    green = str(log.emit("evidence.recorded", log.system("n_ci", "github-actions"), data)["id"])
    after = evaluation(log, g, "passed", evidence=[green], **inputs)
    state = doc(log)
    assert state["conflicts"] == []
    assert state["gate_results"][g][t] == {"result": "passed", "evaluation": after}
    assert state["tasks"][t]["state"] == "open"  # no PR: a passed close gate is not enough
    liar = evaluation(
        log, g, "failed", node="n_dev_box", evidence=[green], violations=missing, **inputs
    )
    [dispute] = doc(log)["conflicts"]
    assert dispute["events"] == sorted([after, liar])
    unseen = evaluation(log, g, "passed", evidence=["sha256:" + "8" * 64], **inputs)
    assert invalid(log) == {unseen: "reference_unknown"}


def test_an_untrusted_evaluation_alone_sets_no_result() -> None:
    log = base()
    trusted = gate(log, [], evaluators=["k_ci"])
    anyone = gate(log, [])
    evaluation(log, trusted, "passed", node="n_dev_box")
    by_dev = evaluation(log, anyone, "passed", node="n_dev_box")
    results = doc(log)["gate_results"]
    assert trusted not in results
    assert results[anyone][PR_KEY] == {"result": "passed", "evaluation": by_dev}


def test_only_a_disagreeing_evaluation_reopens_a_resolved_dispute() -> None:
    # Spec question 0020, item 3.
    log = base()
    g = gate(log, [], evaluators=["k_ci"])
    forged = evaluation(log, g, "passed", node="n_dev_box")
    evaluation(log, g, "failed")
    closing = evaluation(log, g, "failed", commit="c2")
    evaluation(log, g, "failed", node="n_dev_box")  # agrees with the resolver
    [dispute] = doc(log)["conflicts"]
    assert dispute["resolved_by"] == closing and forged in dispute["events"]
    evaluation(log, g, "passed", node="n_dev_box", index_hash="sha256:" + "7" * 64)
    [dispute] = doc(log)["conflicts"]
    assert "resolved_by" not in dispute
    assert doc(log)["gate_results"][g][PR_KEY] == {"result": "disputed", "evaluation": closing}


def test_a_dispute_takes_the_scope_its_gates_rules_share() -> None:
    # Spec question 0020, item 5 (as rule violations, decision 0073).
    log = base()
    log.onboard("p_luis", "p_ana", ["decider"])
    init = initiative(log)
    log.onboard("p_luis", "p_eva", ["decider"], scope=init)
    rule = propose(log, GREEN_CI, scope=init)
    sign(log, rule)
    scoped = gate(log, [rule], evaluators=["k_ci"])
    mixed = gate(log, [rule, define(log, NO_ERRORS)], evaluators=["k_ci"])
    for g in (scoped, mixed):
        evaluation(log, g, "passed", rule_versions=[rule])
        evaluation(log, g, "failed", node="n_dev_box", rule_versions=[rule])
    state = doc(log)
    assert (dispute_scope(state, scoped), dispute_scope(state, mixed)) == (init, "team")
    items = {i["subject"]: i for i in state["inbox"] if i.get("conflict") == "gate_disputed"}
    assert items[scoped]["scope"] == init and "p_eva" in items[scoped]["to"]
    assert items[mixed]["scope"] == "team" and "p_eva" not in items[mixed]["to"]


def test_the_dispute_signal_anchors_its_target() -> None:
    # Spec question 0024, item 4: the conventions of appendix A, and the `task` anchor.
    log = base()
    t = task(log, initiative(log))
    g = gate(log, [], evaluators=["k_ci"])
    on_pr = [
        evaluation(log, g, r, node=n) for r, n in (("passed", "n_ci"), ("failed", "n_dev_box"))
    ]
    on_task = [
        evaluation(log, g, r, node=n, target=t)
        for r, n in (("passed", "n_ci"), ("failed", "n_dev_box"))
    ]
    state = doc(log)
    by_target = {d["target"]: d for d in unsignaled_disputes(state)}
    first = log.by_id[on_pr[0]]["data"]
    assert dispute_signal(state, by_target[PR_KEY], first) == {
        "severity": 2,
        "scope": "team",
        "anchors": [PR, {"kind": "commit", "repo": API, "sha": "c1"}],
        "evaluations": sorted(on_pr),
    }
    signal = dispute_signal(state, by_target[t], log.by_id[on_task[0]]["data"])
    assert signal["anchors"] == [{"kind": "task", "task": t}]
    emitted = log.emit(
        "signal.raised",
        log.system("n_ci", "gate"),
        {**signal, "reason": "gate disputed"},
    )
    assert doc(log)["signals"][emitted["id"]]["evaluations"] == sorted(on_task)


def test_a_signal_whose_disputes_are_resolved_leaves_the_inbox() -> None:
    # Spec question 0020, item 6.
    log = base()
    g = gate(log, [], evaluators=["k_ci"])
    disputed = [evaluation(log, g, "passed", node="n_dev_box"), evaluation(log, g, "failed")]
    data = {"severity": 2, "reason": "disputed", "anchors": [], "evaluations": sorted(disputed)}
    signal = str(log.emit("signal.raised", log.system("n_ci", "gate"), data)["id"])
    other = str(log.emit("signal.raised", log.agent("p_luis"), {**data, "evaluations": []})["id"])

    def shown() -> set[str]:
        return {i["subject"] for i in doc(log)["inbox"] if i["kind"] == "signal"}

    assert shown() == {signal, other}
    evaluation(log, g, "failed", commit="c2")
    assert shown() == {other}
    assert doc(log)["signals"][signal]["state"] == "raised"  # not handled: only not shown


# -- what the web shows of gates (decisions 0088 and 0089) -------------------------


def test_admins_with_a_passkey_may_configure_gates() -> None:
    log = base()
    log.add_person("p_luis", "p_ana")
    log.grant("p_luis", "p_ana", "admin")  # no passkey: she cannot sign yet
    log.onboard("p_luis", "p_eva", ["decider"])
    state = doc(log)
    assert gate_actions(state, "p_luis") == ["gate.configured"]
    assert gate_actions(state, "p_ana") == []
    assert gate_actions(state, "p_eva") == []
    assert gate_actions(state, "p_nobody") == []


def test_a_gates_evaluations_in_canonical_order_with_those_invalid_by_authority() -> None:
    log = base()
    strict = gate(log, [], strict=True, evaluators=["k_ci"])
    other = gate(log, [])
    trusted = evaluation(log, strict, "failed")
    forged = evaluation(log, strict, "passed", node="n_dev_box")
    evaluation(log, other, "passed")
    later = evaluation(log, strict, "passed", commit="c2")
    state = doc(log)
    assert invalid(log) == {forged: "untrusted_evaluator"}
    # Readers flag the forged one with `invalid_by_authority`, as on a task's timeline.
    assert gate_evaluations(state, log.events, strict) == [trusted, forged, later]
    assert gate_evaluations(state, log.events, other) != []
    with pytest.raises(KeyError):
        gate_evaluations(state, log.events, "sha256:" + "0" * 64)


# -- close gates evaluated by a node (spec question 0026, item 4; decision 0119) ------


def merged_task(log: Any, number: int = 7, sha: str = "c1", merge: str = "m1") -> str:
    """A task whose session's commit is on a PR, merged with `merge` as its merge commit."""
    t = task(log, initiative(log))
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})
    commit(log, sha, session=session["id"])
    pr(log, "pr_opened", [sha], number=number)
    pr(log, "pr_merged", [sha, merge], number=number, merge_commit=merge)
    return t


def test_a_close_evaluation_is_due_once_every_pr_of_a_task_is_merged() -> None:
    log = base()
    t = task(log, initiative(log))
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})
    commit(log, "c1", session=session["id"])
    pr(log, "pr_opened", ["c1"])
    rule = define(log, GREEN_CI)
    g = gate(log, [rule], point="close", evaluators=["k_ci"])
    green, _ = ci(log, 1, "c1", "success", workflow="CI")
    assert close_evaluations_due(doc(log), log.events, "k_ci") == []  # its PR is open
    pr(log, "pr_merged", ["c1", "m1"], merge_commit="m1")
    state = doc(log)
    assert state["tasks"][t]["state"] == "in_review"  # no result for the close gate yet
    # A key that does not set the gate's results evaluates nothing: it could only dispute.
    assert close_evaluations_due(state, log.events, "k_dev_box") == []
    # A run still open on one of the PR's commits: its evidence is not ingested yet.
    assert close_evaluations_due(state, log.events, "k_ci", waiting={(API, "m1")}) == []
    assert close_evaluations_due(state, log.events, "k_ci", waiting={(API, "c9")}) != []
    [due] = close_evaluations_due(state, log.events, "k_ci")
    assert due == {
        "gate": g,
        "target": t,
        "commit": "m1",
        "scanner_version": "none",
        "index_hash": "none",
        "rule_versions": [rule],
        "evidence": [green],
        "result": "passed",
        "violations": [],
    }
    evaluation(log, g, "passed", **{k: v for k, v in due.items() if k != "result"})
    state = doc(log)
    assert state["tasks"][t]["state"] == "done"
    # The same evaluation is never due twice, while its inputs do not change.
    assert close_evaluations_due(state, log.events, "k_ci") == []
    red, refs = ci(log, 2, "m1", "failure", workflow="CI")  # CI on main after the merge
    [again] = close_evaluations_due(doc(log), log.events, "k_ci")
    assert (again["evidence"], again["result"]) == ([red], "failed")
    assert again["violations"][0]["anchors"] == refs


def test_a_close_gate_configured_later_is_due_for_tasks_already_done() -> None:
    log = base()
    passing = merged_task(log)
    ci(log, 1, "c1", "success", workflow="CI")
    failing = merged_task(log, number=8, sha="c2", merge="m2")
    ci(log, 2, "m2", "failure", workflow="CI")
    cancelled = merged_task(log, number=9, sha="c3", merge="m3")
    log.emit("task.cancelled", log.person("p_luis"), {"task": cancelled})
    state = doc(log)
    assert [state["tasks"][t]["state"] for t in (passing, failing)] == ["done", "done"]
    g = gate(log, [define(log, GREEN_CI)], point="close")
    state = doc(log)
    assert [state["tasks"][t]["state"] for t in (passing, failing)] == ["in_review"] * 2
    # A gate without evaluators: any node key's evaluations set its results.
    due = close_evaluations_due(state, log.events, "k_ci")
    assert [(d["target"], d["result"]) for d in due] == sorted(
        [(passing, "passed"), (failing, "failed")]
    )  # sorted by gate, then task; a cancelled task is not evaluated
    for data in due:
        evaluation(log, g, data["result"], **{k: v for k, v in data.items() if k != "result"})
    state = doc(log)
    assert [state["tasks"][t]["state"] for t in (passing, failing)] == ["done", "in_review"]
    assert close_evaluations_due(state, log.events, "k_dev_box") == []


def test_close_evaluations_name_the_merge_commit_of_the_pr_merged_last() -> None:
    log = base()
    t = task(log, initiative(log))
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})
    for sha in ("c1", "c2"):
        commit(log, sha, session=session["id"])
    pr(log, "pr_opened", ["c1"], number=7)
    pr(log, "pr_opened", ["c2"], number=8)
    pr(log, "pr_merged", ["c2", "m8"], number=8, merge_commit="m8")
    assert close_commit(doc(log), log.events, t) == "m8"
    pr(log, "pr_merged", ["c1", "m7"], number=7, merge_commit="m7")
    # PR 7 merged last: its merge commit, whatever the PR numbers.
    assert close_commit(doc(log), log.events, t) == "m7"
    without = merged_task(log, number=9, sha="c3", merge="m9")
    assert close_commit(doc(log), log.events, without) == "m9"
    other = task(log, initiative(log))
    assert close_commit(doc(log), log.events, other) is None


def test_close_gates_that_are_replaced_or_enforce_structural_rules_are_not_evaluated() -> None:
    log = base()
    merged_task(log)
    ci(log, 1, "c1", "success", workflow="CI")
    green = define(log, GREEN_CI)
    old = gate(log, [green], point="close")
    replacement = gate(log, [green], point="close", replaces=old)
    gate(log, [green, define(log, NOT_DEPEND)], point="close")  # needs the scanner
    gate(log, [green], point="merge")
    strict = gate(log, [green], point="close", strict=True, evaluators=["k_ci"])
    gate(log, [green], point="close", strict=True)  # accepts no evaluation at all
    state = doc(log)
    assert {d["gate"] for d in close_evaluations_due(state, log.events, "k_ci")} == {
        replacement,
        strict,
    }
    assert {d["gate"] for d in close_evaluations_due(state, log.events, "k_dev_box")} == {
        replacement
    }


def test_the_ci_runs_of_a_failed_close_gates_commits_are_listed_again() -> None:
    # Spec question 0042, item 5 (b): Agatha decision 33de6211, decision 0120.
    log = base()
    failing = merged_task(log)
    ci(log, 1, "c1", "success", workflow="CI")
    ci(log, 2, "m1", "failure", workflow="CI")  # CI on main after the merge
    passing = merged_task(log, number=8, sha="c2", merge="m2")
    ci(log, 3, "c2", "success", workflow="CI")
    rule = define(log, GREEN_CI)
    g = gate(log, [rule], point="close", evaluators=["k_ci"])
    other = gate(log, [rule], point="close", evaluators=["k_dev_box"])
    for data in close_evaluations_due(doc(log), log.events, "k_ci"):
        evaluation(log, g, data["result"], **{k: v for k, v in data.items() if k != "result"})
    for data in close_evaluations_due(doc(log), log.events, "k_dev_box"):
        evaluation(
            log,
            other,
            data["result"],
            node="n_dev_box",
            **{k: v for k, v in data.items() if k not in ("result", "gate")},
        )
    state = doc(log)
    assert state["gate_results"][g][failing]["result"] == "failed"
    assert state["gate_results"][g][passing]["result"] == "passed"
    # Only the commit of the run at fault, for the gates this key evaluates.
    assert close_rerun_commits(state, log.events, "k_ci") == [(API, "m1")]
    assert close_rerun_commits(state, log.events, "k_dev_box") == [(API, "m1")]
    assert close_rerun_commits(state, log.events, "k_luis_mac") == []
    # The run is re-run: the task passes, and its commits are not listed again.
    ci(log, 2, "m1", "success", workflow="CI")
    [again] = close_evaluations_due(doc(log), log.events, "k_ci")
    evaluation(log, g, "passed", **{k: v for k, v in again.items() if k != "result"})
    assert close_rerun_commits(doc(log), log.events, "k_ci") == []
