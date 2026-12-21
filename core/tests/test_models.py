"""Pydantic models for the envelope and every payload type."""

import json
from pathlib import Path
from typing import Any, get_args

import pytest
from agatha_core.catalog import CATALOG
from agatha_core.models import (
    ANCHOR_FIELDS,
    PAYLOADS,
    RULE_FIELDS,
    AgentActor,
    AnalysisCounts,
    DeliveryObserved,
    EvidenceRecorded,
    RoleChange,
    TraceLevel,
    anchor_problem,
    describe,
    parse_data,
    parse_envelope,
    rule_problem,
)
from pydantic import BaseModel, ValidationError

VECTORS = Path(__file__).resolve().parents[2] / "spec" / "vectors"
EID = "sha256:" + "a" * 64
COUNTS = {"error": 0, "warning": 1, "note": 2, "none": 0}
ANALYSIS = {"kind": "analysis", "result": "completed", "refs": [], "source": "semgrep"}


def vector_events() -> list[dict[str, Any]]:
    data = json.loads((VECTORS / "structural.json").read_text(encoding="utf-8"))
    events: list[dict[str, Any]] = data["events"]
    return events


def test_every_catalog_type_has_a_payload_model() -> None:
    assert sorted(PAYLOADS) == sorted(CATALOG.types)


@pytest.mark.parametrize("type_name", sorted(CATALOG.types))
def test_payload_model_requires_exactly_catalog_fields(type_name: str) -> None:
    model: type[BaseModel] = PAYLOADS[type_name]
    required = {
        (field.alias or name) for name, field in model.model_fields.items() if field.is_required()
    }
    assert required == set(CATALOG.types[type_name].data)


def literal_values(model: type[BaseModel], field: str) -> tuple[object, ...]:
    annotation = model.model_fields[field].annotation
    return get_args(annotation)


def test_enums_match_catalog() -> None:
    assert literal_values(DeliveryObserved, "kind") == CATALOG.enums["delivery.kind"]
    assert literal_values(EvidenceRecorded, "kind") == CATALOG.enums["evidence.kind"]
    assert literal_values(PAYLOADS["attempt.recorded"], "result") == CATALOG.enums["attempt.result"]
    assert literal_values(PAYLOADS["gate.configured"], "point") == CATALOG.enums["gate.point"]
    assert literal_values(PAYLOADS["key.registered"], "key_class") == CATALOG.enums["key_class"]
    assert (
        literal_values(PAYLOADS["dependency.proposed"], "origin")
        == CATALOG.enums["dependency.origin"]
    )
    assert get_args(get_args(TraceLevel)[0]) == CATALOG.enums["trace_level"]
    assert tuple(AnalysisCounts.model_fields) == CATALOG.enums["analysis.level"]
    assert literal_values(RoleChange, "role") == CATALOG.roles


@pytest.mark.parametrize("event", vector_events(), ids=lambda e: e["type"])
def test_vector_events_parse(event: dict[str, Any]) -> None:
    envelope = parse_envelope(event)
    assert envelope.id == event["id"]
    parse_data(event["type"], event["data"])


def test_payloads_accept_extra_fields() -> None:
    model = parse_data("signal.raised", {"severity": 1, "reason": "x", "anchors": [], "note": 1})
    assert model.model_extra == {"note": 1}


@pytest.mark.parametrize(
    ("type_name", "data", "where"),
    [
        ("session.started", {"task": EID, "trace_level": 4}, "trace_level"),
        ("session.started", {"task": EID, "trace_level": True}, "trace_level"),
        ("session.started", {"task": "t1", "trace_level": 2}, "task"),
        ("attempt.recorded", {"session": EID, "result": "maybe", "anchors": []}, "result"),
        (
            "delivery.observed",
            {"kind": "pr_merged", "repo": "https://github.com/org/api", "ref": 1, "anchors": []},
            "repo",
        ),
        (
            "delivery.observed",
            {"kind": "pr_merged", "repo": "github.com/org/api.git", "ref": 1, "anchors": []},
            "repo",
        ),
        (
            "delivery.observed",
            {"kind": "commit", "repo": "github.com/Org/api", "ref": "abc", "anchors": []},
            "repo",
        ),
        (
            "step.recorded",
            {"session": EID, "anchors": [{"kind": "file", "repo": "github.com/o/r", "path": "a"}]},
            "anchors.0.file.commit",
        ),
        ("step.recorded", {"session": EID, "anchors": [{"kind": "url"}]}, "anchors.0"),
        ("role.granted", {"person": "p", "role": "owner", "scope": "team"}, "role"),
        ("role.granted", {"person": "p", "role": "dev", "scope": "org"}, "scope"),
        ("gate.configured", {"point": "merge", "rules": [], "strict": 1}, "strict"),
        ("signal.raised", {"severity": "high", "reason": "x", "anchors": []}, "severity"),
        (
            "delivery.observed",
            {
                "kind": "commit",
                "repo": "github.com/o/r",
                "ref": "a",
                "anchors": [],
                "sessions": EID,
            },
            "sessions",
        ),
        (
            "delivery.observed",
            {
                "kind": "commit",
                "repo": "github.com/o/r",
                "ref": "a",
                "anchors": [],
                "sessions": ["s"],
            },
            "sessions.0",
        ),
        ("evidence.recorded", {"kind": "ci", "result": "x", "refs": [], "repo": "o/R"}, "repo"),
        ("evidence.recorded", {"kind": "ci", "result": "x", "refs": [], "ref": ""}, "ref"),
        (
            "decision.proposed",
            {
                "subject": "s",
                "alternatives": ["a"],
                "recommended": 0,
                "scope": "team",
                "anchors": [],
                "rule": "must_not_depend",
            },
            "rule",
        ),
        ("gate.configured", {"point": "merge", "rules": ["r1"], "strict": False}, "rules.0"),
        ("evidence.recorded", {**ANALYSIS, "source": ""}, "source"),
        ("evidence.recorded", {**ANALYSIS, "counts": {"error": 1}}, "counts.warning"),
        ("evidence.recorded", {**ANALYSIS, "counts": {**COUNTS, "error": -1}}, "counts.error"),
        ("evidence.recorded", {**ANALYSIS, "counts": {**COUNTS, "info": 1}}, "counts.info"),
        ("evidence.recorded", {**ANALYSIS, "new": -1}, "new"),
        ("evidence.recorded", {**ANALYSIS, "new": True}, "new"),
        ("evidence.recorded", {**ANALYSIS, "new_counts": {"error": 1}}, "new_counts.warning"),
        ("evidence.recorded", {**ANALYSIS, "new_counts": {**COUNTS, "note": -1}}, "new_counts"),
        (
            "evidence.recorded",
            {"kind": "ci", "result": "x", "refs": [], "workflow": ""},
            "workflow",
        ),
        ("evidence.recorded", {"kind": "ci", "result": "x", "refs": [], "workflow": 1}, "workflow"),
        (
            "signal.raised",
            {"severity": 2, "reason": "x", "anchors": [], "evaluations": ["e1"]},
            "evaluations.0",
        ),
    ],
)
def test_invalid_payloads(type_name: str, data: dict[str, Any], where: str) -> None:
    with pytest.raises(ValidationError) as exc:
        parse_data(type_name, data)
    assert describe(exc.value).startswith(where)


@pytest.mark.parametrize("type_name", ["dependency.confirmed", "proposal.dismissed"])
def test_confirmations_and_dismissals_name_one_proposal_or_a_list(type_name: str) -> None:
    ids = sorted("sha256:" + d * 64 for d in "abc")
    assert parse_data(type_name, {"proposal": ids[0]}).model_dump(exclude_none=True) == {
        "proposal": ids[0]
    }
    assert parse_data(type_name, {"proposals": ids}).model_dump(exclude_none=True) == {
        "proposals": ids
    }
    cases: list[tuple[dict[str, Any], str]] = [
        ({}, "proposal: one of proposal, proposals is required"),
        ({"proposal": ids[0], "proposals": ids[1:]}, "proposal: only one of proposal, proposals"),
        ({"proposals": ids[::-1]}, "proposals: must be sorted and without repeats"),
        ({"proposals": ids[:1]}, "proposals: must hold 2 to 256 event ids"),
        ({"proposals": [ids[0], "T-1"]}, "proposals: must be a list of event ids"),
    ]
    for data, problem in cases:
        with pytest.raises(ValidationError) as exc:
            parse_data(type_name, data)
        assert describe(exc.value) == problem


def test_dependency_from_alias() -> None:
    model = parse_data(
        "dependency.proposed", {"from": EID, "to": EID, "origin": "code", "anchors": []}
    )
    assert model.model_dump(by_alias=True)["from"] == EID


def test_agent_tool_validated() -> None:
    AgentActor.model_validate({"kind": "agent", "person": "p", "tool": "other:aider"})
    with pytest.raises(ValidationError):
        AgentActor.model_validate({"kind": "agent", "person": "p", "tool": "aider"})


def test_envelope_rejects_unknown_top_level_fields() -> None:
    event = dict(vector_events()[0], extra=1)
    with pytest.raises(ValidationError):
        parse_envelope(event)


def test_evidence_refs_accept_anchors_and_ids() -> None:
    model = parse_data(
        "evidence.recorded",
        {
            "kind": "ci",
            "result": "passed",
            "refs": [EID, {"kind": "ci", "provider": "gh", "run": 9}],
        },
    )
    assert isinstance(model, EvidenceRecorded)
    assert len(model.refs) == 2


def test_delivery_sessions_and_evidence_repo_ref() -> None:
    delivery = parse_data(
        "delivery.observed",
        {"kind": "pr_closed", "repo": "github.com/o/r", "ref": 3, "anchors": [], "sessions": [EID]},
    )
    assert isinstance(delivery, DeliveryObserved)
    assert delivery.sessions == [EID]
    evidence = parse_data(
        "evidence.recorded",
        {"kind": "ci", "result": "success", "refs": [], "repo": "github.com/o/r", "ref": "9/1"},
    )
    assert isinstance(evidence, EvidenceRecorded)
    assert (evidence.repo, evidence.ref) == ("github.com/o/r", "9/1")
    # The CI workflow that ran (spec section 6; decision 0103).
    with_workflow = parse_data(
        "evidence.recorded", {"kind": "ci", "result": "success", "refs": [], "workflow": "CI"}
    )
    assert isinstance(with_workflow, EvidenceRecorded) and with_workflow.workflow == "CI"


def test_rules_gate_rules_analysis_and_dispute_signals_are_typed() -> None:
    rule = {"kind": "must_not_depend", "from": "core/**", "to": "node/**"}
    proposed = parse_data(
        "decision.proposed",
        {
            "subject": "s",
            "alternatives": ["a"],
            "recommended": 0,
            "scope": "team",
            "anchors": [],
            "rule": rule,
        },
    )
    assert proposed.model_dump()["rule"] == rule
    gate = parse_data("gate.configured", {"point": "close", "rules": [EID], "strict": False})
    assert gate.model_dump()["rules"] == [EID]
    found = parse_data("evidence.recorded", {**ANALYSIS, "counts": COUNTS, "new": 3})
    assert isinstance(found, EvidenceRecorded)
    assert (found.source, found.new) == ("semgrep", 3)
    assert found.counts is not None and found.counts.model_dump() == COUNTS
    fresh = {**COUNTS, "note": 1}
    found = parse_data("evidence.recorded", {**ANALYSIS, "new": 1, "new_counts": fresh})
    assert isinstance(found, EvidenceRecorded)
    assert found.new_counts is not None and found.new_counts.model_dump() == fresh
    signal = parse_data(
        "signal.raised", {"severity": 2, "reason": "x", "anchors": [], "evaluations": [EID]}
    )
    assert signal.model_dump()["evaluations"] == [EID]


# -- rules checked on receipt (spec question 0018, item 5; decision 0099) -----------------

PROPOSAL = {"subject": "s", "alternatives": ["a"], "recommended": 0, "scope": "team", "anchors": []}
NOT_DEPEND = {"kind": "must_not_depend", "from": "core/**", "to": "node/**"}
THRESHOLD = {"kind": "threshold", "source": "semgrep", "metric": "error", "op": "<=", "value": 0}


def test_every_field_of_a_known_rule_kind_has_a_check() -> None:
    fields = [*CATALOG.rules.values(), *CATALOG.rules_optional.values()]
    assert {f for found in fields for f in found} == set(RULE_FIELDS)
    assert set(CATALOG.rules_optional) <= set(CATALOG.rules)
    assert CATALOG.rules_optional["requires_evidence"] == ("workflow",)
    assert set(CATALOG.rules) == {
        "must_not_depend",
        "only_via",
        "layers",
        "requires_evidence",
        "threshold",
    }


@pytest.mark.parametrize(
    "rule",
    [
        NOT_DEPEND,
        {**NOT_DEPEND, "note": "extra fields are allowed"},
        {"kind": "only_via", "from": "src/**", "to": "external:httpx", "via": "src/http/**"},
        {"kind": "layers", "order": ["web/**"]},
        {"kind": "requires_evidence", "evidence_kind": "ci", "result": "success"},
        {"kind": "requires_evidence", "evidence_kind": "ci", "result": "success", "workflow": "CI"},
        THRESHOLD,
        {**THRESHOLD, "metric": "new", "op": "!=", "value": -1},
        {**THRESHOLD, "metric": "new.error", "op": "==", "value": 0},
        {**THRESHOLD, "metric": "new.none", "op": "<", "value": 5},
        {"kind": "coverage", "min": "eighty"},  # an unknown kind is never checked
    ],
)
def test_well_formed_and_unknown_rules_are_valid(rule: dict[str, Any]) -> None:
    assert rule_problem(rule) is None
    parse_data("rule.defined", {"rule": rule, "scope": "team"})
    parse_data("decision.proposed", {**PROPOSAL, "rule": rule})
    parse_data("decision.proposed", {**PROPOSAL, "alternatives": ["a", {"rule": rule}]})


@pytest.mark.parametrize(
    ("rule", "problem"),
    [
        ([NOT_DEPEND], "must be an object"),
        ({"from": "a/**"}, "kind must be a non-empty string"),
        ({"kind": ""}, "kind must be a non-empty string"),
        ({"kind": "must_not_depend", "from": "core/**"}, "to is missing"),
        ({**NOT_DEPEND, "from": ""}, "from must be a non-empty string"),
        ({"kind": "only_via", "from": "a", "to": "b", "via": 3}, "via must be a non-empty string"),
        ({"kind": "layers", "order": []}, "order must be a non-empty list of non-empty strings"),
        ({"kind": "layers", "order": ["a", ""]}, "order must be a non-empty list"),
        (
            {"kind": "requires_evidence", "evidence_kind": "lint", "result": "passed"},
            "evidence_kind must be one of tests, review, ci, analysis, manual",
        ),
        ({"kind": "requires_evidence", "evidence_kind": "ci"}, "result is missing"),
        ({**THRESHOLD, "source": ""}, "source must be a non-empty string"),
        ({**THRESHOLD, "metric": "coverage"}, "metric must be one of new, error, warning"),
        ({**THRESHOLD, "metric": "new.info"}, "metric must be one of new, error, warning"),
        ({**THRESHOLD, "metric": "new_error"}, "metric must be one of new, error, warning"),
        (
            {
                "kind": "requires_evidence",
                "evidence_kind": "ci",
                "result": "success",
                "workflow": "",
            },
            "workflow must be a non-empty string",
        ),
        (
            {
                "kind": "requires_evidence",
                "evidence_kind": "ci",
                "result": "ok",
                "workflow": ["CI"],
            },
            "workflow must be a non-empty string",
        ),
        ({**THRESHOLD, "op": "~"}, "op must be one of <, <=, ==, !=, >=, >"),
        ({**THRESHOLD, "value": True}, "value must be an integer"),
        ({**THRESHOLD, "value": "0"}, "value must be an integer"),
    ],
)
def test_a_malformed_rule_makes_its_event_invalid(rule: Any, problem: str) -> None:
    found = rule_problem(rule)
    assert found is not None and found.startswith(problem)
    if isinstance(rule, dict):
        for type_name, data in (
            ("rule.defined", {"rule": rule, "scope": "team"}),
            ("decision.proposed", {**PROPOSAL, "rule": rule}),
        ):
            with pytest.raises(ValidationError) as exc:
                parse_data(type_name, data)
            assert describe(exc.value) == f"rule: {found}"
    alternatives = ["keep", {"id": "b", "title": "Enforce", "rule": rule}]
    with pytest.raises(ValidationError) as exc:
        parse_data("decision.proposed", {**PROPOSAL, "alternatives": alternatives})
    assert describe(exc.value) == f"alternatives.1.rule: {found}"


def test_a_decision_carries_one_rule_for_every_choice_or_rules_on_alternatives() -> None:
    both = {**PROPOSAL, "rule": NOT_DEPEND, "alternatives": ["a", {"rule": THRESHOLD}]}
    with pytest.raises(ValidationError) as exc:
        parse_data("decision.proposed", both)
    assert describe(exc.value) == (
        "alternatives.1.rule: not with data.rule, the rule of every alternative"
    )
    # Alternatives without a rule stay as they were: strings, or objects of any form.
    parse_data("decision.proposed", {**PROPOSAL, "rule": NOT_DEPEND, "alternatives": [{"id": 1}]})


def test_rule_retired_and_gate_replaces_are_typed() -> None:
    assert parse_data("rule.retired", {"rule": EID}).model_dump()["rule"] == EID
    with pytest.raises(ValidationError):
        parse_data("rule.retired", {"rule": "r1"})
    data = {"point": "merge", "rules": [], "strict": False, "replaces": EID}
    assert parse_data("gate.configured", data).model_dump()["replaces"] == EID
    with pytest.raises(ValidationError) as exc:
        parse_data("gate.configured", {**data, "replaces": "g1"})
    assert describe(exc.value).startswith("replaces")


# -- gate evaluations (spec questions 0019, 0022, 0024; decision 0100) -------------------

EVALUATION = {
    "gate": EID,
    "target": EID,
    "commit": "c1",
    "scanner_version": "none",
    "index_hash": "none",
    "rule_versions": [],
    "result": "passed",
    "violations": [],
}
OTHER = "sha256:" + "b" * 64


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"rule_versions": {}}, "rule_versions: Input should be a valid list"),
        ({"rule_versions": [OTHER, EID]}, "rule_versions: must be sorted and distinct"),
        ({"rule_versions": [EID, EID]}, "rule_versions: must be sorted and distinct"),
        ({"rule_versions": ["v1"]}, "rule_versions.0"),
        ({"violations": [{"kind": "layers"}]}, "violations.0.rule: Field required"),
        ({"violations": ["broken"]}, "violations.0"),
        ({"evidence": [OTHER, EID]}, "evidence: must be sorted and distinct"),
        ({"base": ""}, "base"),
    ],
)
def test_a_gate_evaluation_is_typed(changes: dict[str, Any], problem: str) -> None:
    with pytest.raises(ValidationError) as exc:
        parse_data("gate.evaluated", {**EVALUATION, **changes})
    assert describe(exc.value).startswith(problem)


def test_a_gate_evaluation_may_record_its_base_and_evidence() -> None:
    violation = {"rule": EID, "kind": "layers", "reason": "reference", "from": "a", "to": "b"}
    data = {**EVALUATION, "base": "b1", "evidence": [EID, OTHER], "violations": [violation]}
    assert parse_data("gate.evaluated", data).model_dump()["evidence"] == [EID, OTHER]


def test_a_task_anchor_names_a_task() -> None:
    signal = {"severity": 2, "reason": "x", "anchors": [{"kind": "task", "task": EID}]}
    parse_data("signal.raised", signal)
    with pytest.raises(ValidationError):
        parse_data("signal.raised", {**signal, "anchors": [{"kind": "task", "task": "t1"}]})
    assert CATALOG.anchors["task"] == ("task",)


# -- optional anchor fields (spec section 7; decision 0104) ---------------------------------

FILE = {"kind": "file", "repo": "github.com/o/r", "path": "a.py", "commit": "c1"}
SYMBOL = {"kind": "symbol", "repo": "github.com/o/r", "symbol": "py . a/f().", "commit": "c1"}


def test_file_and_symbol_anchors_may_carry_a_line() -> None:
    assert CATALOG.anchors_optional == {"file": ("line",), "symbol": ("line",)}
    assert set(ANCHOR_FIELDS) == {f for found in CATALOG.anchors_optional.values() for f in found}
    for anchor in (FILE, {**FILE, "line": 1}, {**SYMBOL, "line": 120}, SYMBOL):
        signal = {"severity": 1, "reason": "x", "anchors": [anchor]}
        parse_data("signal.raised", signal)
        assert anchor_problem(signal) is None
    # `line` names nothing on other kinds: an extra field, as any other.
    commit = {"kind": "commit", "repo": "github.com/o/r", "sha": "c1", "line": 0}
    assert anchor_problem({"anchors": [commit]}) is None


@pytest.mark.parametrize("line", [0, -3, True, "12", 1.5, None])
def test_a_line_is_an_integer_of_at_least_one(line: Any) -> None:
    for anchor in (FILE, SYMBOL):
        signal = {"severity": 1, "reason": "x", "anchors": [{**anchor, "line": line}]}
        assert anchor_problem(signal) == "anchors.0: line must be an integer of at least 1"
    refs = [EID, {**FILE, "line": line}]
    evidence = {"kind": "analysis", "result": "completed", "refs": refs}
    assert anchor_problem(evidence) == "refs.1: line must be an integer of at least 1"
