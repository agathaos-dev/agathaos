"""MCP server: tool enumeration (phase 3 acceptance, first item) and tool calls."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import anyio
import pytest
from agatha_core.catalog import CATALOG
from agatha_node import baseline, inbox
from agatha_node.api import create_app
from agatha_node.emit import allowed_types
from agatha_node.gateway import Gateway, find_repo
from agatha_node.mcp_server import (
    INSTRUCTIONS,
    PROPOSE_RULES,
    READ_TOOLS,
    WRITE_TOOLS,
    build_server,
)
from fastapi.testclient import TestClient
from mcp import Client
from nodekit import Fleet, found_team, git

PERSON_ONLY = {n for n, s in CATALOG.types.items() if set(s.actors) == {"person"}}
# Organizations and projects (spec section 6): persons only, never an agent tool.
ORGANIZATION_TYPES = {
    "organization.created",
    "project.created",
    "project.repo_added",
    "project.repo_removed",
    "project.archived",
    "team.organization_set",
    "repo.linked",
    "repo.unlinked",
}


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})


@pytest.fixture
def gateway(fleet: Fleet, tmp_path: Path) -> Callable[[], Gateway]:
    """Gateways to the daemon's app (TestClient) from a linked repository."""
    return linked_gateway(fleet, tmp_path)


def linked_gateway(fleet: Fleet, tmp_path: Path) -> Callable[[], Gateway]:
    home = fleet.homes["n_luis_mac"]
    repo = tmp_path / "api"
    repo.mkdir()
    git(repo, "init", "-q", "--initial-branch=main")
    git(repo, "remote", "add", "origin", "git@github.com:acme/api.git")
    (repo / "src").mkdir()
    (repo / "src" / "limiter.py").write_text("RATE = 10\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    from agatha_node.cli import main

    assert main(["--home", str(home.root), "repo", "link", "--path", str(repo)]) == 0
    app = create_app(home)
    linked = find_repo(repo)

    def make() -> Gateway:
        return Gateway(home, repo=linked, http=TestClient(app))

    return make


def call(server: Any, name: str, args: dict[str, Any] | None = None) -> Any:
    async def run() -> Any:
        async with Client(server) as client:
            result = await client.call_tool(name, args or {})
            assert not result.is_error, result.content
            return result.structured_content

    return anyio.run(run)


def test_tools_are_reads_and_agent_records_only(gateway: Callable[[], Gateway]) -> None:
    server = build_server(gateway, "claude-code")

    async def listed() -> list[Any]:
        async with Client(server) as client:
            return (await client.list_tools()).tools

    tools = anyio.run(listed)
    assert sorted(t.name for t in tools) == sorted([*READ_TOOLS, *WRITE_TOOLS])
    for type_ in WRITE_TOOLS.values():
        assert type_ in allowed_types("agent")
        assert type_ not in PERSON_ONLY
    assert ORGANIZATION_TYPES <= PERSON_ONLY
    assert not ORGANIZATION_TYPES & set(WRITE_TOOLS.values())
    assert not ORGANIZATION_TYPES & set(allowed_types("agent"))
    # No tool creates an organization or a project (docs/decisions/0147).
    assert not {"organization", "project", "org"} & {
        part for t in tools for part in t.name.split("_")
    }
    deciding = {"sign", "confirm", "supersede", "grant", "register", "revoke", "approve"}
    for tool in tools:
        assert not set(tool.name.split("_")) & deciding
    descriptions = {t.name: t.description or "" for t in tools}
    assert INSTRUCTIONS in descriptions["agatha_propose_decision"]
    assert INSTRUCTIONS in descriptions["agatha_task_context"]


def test_each_write_tool_emits_exactly_its_type(
    fleet: Fleet, gateway: Callable[[], Gateway]
) -> None:
    server = build_server(gateway, "claude-code")

    def new_types(name: str, args: dict[str, Any]) -> tuple[list[str], Any]:
        with gateway().node() as node:
            before = {e["id"] for e in node.store.valid_events()}
        result = call(server, name, args)
        with gateway().node() as node:
            after = [e for e in node.store.valid_events() if e["id"] not in before]
            assert node.state().doc["invalid_by_authority"] == []
        assert all(
            e["actor"] == {"kind": "agent", "person": "p_luis", "tool": "claude-code"}
            for e in after
        )
        return [e["type"] for e in after], result

    with gateway().node() as node:
        second = fleet.team.task(node.store, fleet.initiative, "Second task")
    calls: dict[str, dict[str, Any]] = {
        "agatha_start_session": {"task": fleet.task, "trace_level": 3},
        "agatha_record_attempt": {
            "result": "discarded",
            "files": ["src/limiter.py"],
            "note": "too slow",
        },
        "agatha_record_evidence": {
            "kind": "tests",
            "result": "passed",
            "files": ["src/limiter.py"],
        },
        "agatha_propose_decision": {
            "subject": "Limiter algorithm",
            "alternatives": ["token bucket", "sliding window"],
            "recommended": 0,
            "files": ["src/limiter.py"],
        },
        "agatha_propose_task": {"initiative": fleet.initiative, "title": "Document the limiter"},
        "agatha_propose_dependency": {"from_task": fleet.task, "to_task": second},
        "agatha_raise_signal": {"severity": 2, "reason": "limiter blocks health checks"},
        "agatha_end_session": {},
    }
    results = {}
    for name, args in calls.items():
        types, result = new_types(name, args)
        assert types == [WRITE_TOOLS[name]], name
        results[name] = result
    session = results["agatha_start_session"]["session"]

    status = call(server, "agatha_status")
    assert status["tasks_by_state"] == {"in_progress": [fleet.task], "open": [second]}
    context = call(server, "agatha_task_context", {"task": fleet.task})
    assert list(context["sessions"]) == [session]
    assert context["sessions"][session]["attempts"] == 1
    assert len(context["evidence"]) == 1
    decisions = call(server, "agatha_decisions_for", {"anchor": "src/limiter.py"})
    assert [d["subject"] for d in decisions["decisions"].values()] == ["Limiter algorithm"]
    history = call(server, "agatha_history", {"task": fleet.task})
    assert [e["type"] for e in history["events"]][:2] == ["task.created", "session.started"]
    queue = call(server, "agatha_my_queue")
    assert queue == {"person": "p_luis", "tasks": []}


def test_task_history_includes_commits_listing_its_session(
    fleet: Fleet, gateway: Callable[[], Gateway]
) -> None:
    server = build_server(gateway, "claude-code")
    with gateway().node() as node:
        other = fleet.team.task(node.store, fleet.initiative, "Second task")
        sessions = []
        for task in (other, fleet.task):
            event, _ = node.emitter.emit(
                "session.started",
                node.emitter.agent_actor("codex"),
                {"task": task, "trace_level": 2},
            )
            sessions.append(event["id"])
        repo = "github.com/acme/api"
        delivery, _ = node.emitter.emit(
            "delivery.observed",
            node.emitter.system_actor("git"),
            {
                "kind": "commit",
                "repo": repo,
                "ref": "c1",
                "anchors": [{"kind": "commit", "repo": repo, "sha": "c1"}],
                "session": sessions[0],
                "sessions": sessions,
            },
        )
        assert node.state().doc["invalid_by_authority"] == []
    history = call(server, "agatha_history", {"task": fleet.task})
    assert delivery["id"] in [e["id"] for e in history["events"]]


def test_a_proposed_decision_can_carry_a_rule(fleet: Fleet, gateway: Callable[[], Gateway]) -> None:
    # SPEC section 8: a decision.proposed MAY carry `data.rule`; its version is the
    # proposal's id, in force once a person signs it (decision 0090).
    server = build_server(gateway, "claude-code")
    rule = {"kind": "must_not_depend", "from": "src/payments/**", "to": "src/inventory/**"}
    proposed = call(
        server,
        "agatha_propose_decision",
        {
            "subject": "Payments must not reach into inventory",
            "alternatives": ["enforce the rule", "no rule"],
            "recommended": 0,
            "rule": rule,
        },
    )
    assert proposed["status"] == "valid"
    with gateway().node() as node:
        event = node.store.get(proposed["id"])
        doc = node.state().doc
    assert event is not None and event.event is not None
    assert event.event["actor"]["kind"] == "agent"
    assert event.event["data"]["rule"] == rule
    assert doc["rules"][proposed["id"]]["rule"] == rule
    assert doc["rules"][proposed["id"]]["origin"] == "decision.proposed"
    assert doc["rules"][proposed["id"]]["in_force"] is False  # nobody signed it


def test_a_decision_without_a_rule_has_no_rule_field(
    gateway: Callable[[], Gateway],
) -> None:
    server = build_server(gateway, "claude-code")
    proposed = call(
        server,
        "agatha_propose_decision",
        {"subject": "Limiter algorithm", "alternatives": ["token bucket"], "recommended": 0},
    )
    with gateway().node() as node:
        event = node.store.get(proposed["id"])
    assert event is not None and event.event is not None
    assert "rule" not in event.event["data"]


def test_each_alternative_of_a_proposed_decision_can_carry_a_rule(
    gateway: Callable[[], Gateway],
) -> None:
    # Spec question 0026, item 1 (option B): the signed alternative's rule is in force.
    server = build_server(gateway, "claude-code")
    rule = {"kind": "must_not_depend", "from": "core/**", "to": "node/**"}
    alternatives = [{"title": "Enforce it", "rule": rule}, "Do not enforce it"]
    proposed = call(
        server,
        "agatha_propose_decision",
        {"subject": "Core never imports the node", "alternatives": alternatives, "recommended": 0},
    )
    assert proposed["status"] == "valid"
    with gateway().node() as node:
        event = node.store.get(proposed["id"])
        doc = node.state().doc
    assert event is not None and event.event is not None
    assert event.event["data"]["alternatives"] == alternatives
    assert "rule" not in event.event["data"]
    # A version with no rule until a person signs an alternative (decision 0097).
    assert doc["rules"][proposed["id"]] == {
        "scope": "team",
        "origin": "decision.proposed",
        "in_force": False,
    }


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"rule": {"kind": "no_such_kind"}}, "unknown rule kind"),
        ({"rule": {"from": "src/**", "to": "lib/**"}}, "kind must be a non-empty string"),
        ({"rule": {"kind": "must_not_depend", "from": "src/**"}}, "rule: to is missing"),
        (
            {"alternatives": [{"title": "yes", "rule": {"kind": "layers", "order": "a"}}]},
            "alternatives.0.rule: order must be a non-empty list",
        ),
        (
            {"alternatives": [{"title": "yes", "rule": {"kind": "typo"}}]},
            "unknown rule kind",
        ),
        (
            {
                "rule": {"kind": "layers", "order": ["a/**"]},
                "alternatives": [{"title": "yes", "rule": {"kind": "layers", "order": ["b/**"]}}],
            },
            "not with data.rule",
        ),
    ],
)
def test_a_malformed_or_unknown_rule_is_refused(
    gateway: Callable[[], Gateway], data: dict[str, Any], message: str
) -> None:
    server = build_server(gateway, "claude-code")
    with gateway().node() as node:
        before = len(node.store.valid_events())

    async def run() -> Any:
        async with Client(server) as client:
            arguments = {"subject": "A rule", "alternatives": ["yes"], "recommended": 0, **data}
            return await client.call_tool("agatha_propose_decision", arguments)

    result = anyio.run(run)
    assert result.is_error
    assert message in str(result.content)
    with gateway().node() as node:
        assert len(node.store.valid_events()) == before


def test_repo_summary_reads_what_agatha_baseline_graph_wrote(
    gateway: Callable[[], Gateway],
) -> None:
    server = build_server(gateway, "claude-code")
    repo = gateway().repo
    assert repo is not None

    async def summary() -> Any:
        async with Client(server) as client:
            return await client.call_tool("agatha_repo_summary", {})

    missing = anyio.run(summary)
    assert missing.is_error
    assert "run `agatha baseline graph` there" in str(missing.content)

    graph = {
        "index_hash": "sha256:" + "1" * 64,
        "files": [{"path": "src/limiter.py", "language": "Python"}],
        "edges": [{"from": "src/limiter.py", "to": "external:python-stdlib", "references": 2}],
        "symbols": [],
    }
    written = {**baseline.summarize(graph), "repo": "github.com/acme/api", "commit": "0" * 40}
    baseline.write(written, baseline.default_out(repo.root))
    shown = call(server, "agatha_repo_summary")
    assert shown == {**written, "head": repo.head(), "stale": True, "candidate_rules": []}
    baseline.write({**written, "commit": repo.head()}, baseline.default_out(repo.root))
    assert call(server, "agatha_repo_summary")["stale"] is False


def test_repo_summary_returns_the_domains_of_a_modular_monolith(
    gateway: Callable[[], Gateway],
) -> None:
    # Decision 0187: modules below wrapper directories, and the rules between them.
    server = build_server(gateway, "claude-code")
    repo = gateway().repo
    assert repo is not None
    recorded = Path(__file__).parent / "fixtures" / "scanner" / "graph-domains.json"
    graph = json.loads(recorded.read_text())
    written = {**baseline.summarize(graph), "repo": "github.com/acme/api", "commit": repo.head()}
    baseline.write(written, baseline.default_out(repo.root))
    shown = call(server, "agatha_repo_summary")
    names = [m["name"] for m in shown["modules"]]
    assert names[0] == "src/app/commerce" and "src/app/users" in names and "src" not in names
    assert {"kind": "must_not_depend", "from": "src/app/users/**", "to": "src/app/commerce/**"} in [
        r["rule"] for r in shown["candidate_rules"]
    ]


def test_the_agent_step_of_a_baseline_proposes_rules_that_reach_the_inbox(
    tmp_path: Path,
) -> None:
    # Decision 0138: an MCP prompt asks the agent to propose the candidate rules of the
    # summary as decisions; they reach the inbox and nothing is in force until signed.
    # A rationale is sealed with the node's content key: encryption keys registered.
    fleet = found_team(tmp_path / "fleet", nodes={"n_luis_mac": "p_luis"}, encryption=True)
    gateway = linked_gateway(fleet, tmp_path)
    server = build_server(gateway, "claude-code")
    repo = gateway().repo
    assert repo is not None

    async def prompt() -> Any:
        async with Client(server) as client:
            listed = (await client.list_prompts()).prompts
            got = await client.get_prompt(baseline.PROMPT)
            return listed, got

    listed, got = anyio.run(prompt)
    assert [p.name for p in listed] == [baseline.PROMPT]
    assert INSTRUCTIONS in (listed[0].description or "")
    assert got.messages[0].content.text == PROPOSE_RULES
    for named in ("agatha_repo_summary", "candidate_rules", "agatha_propose_decision"):
        assert named in PROPOSE_RULES

    edges = [
        ("src/api/orders.py", "src/domain/order.py", 4),
        ("src/api/orders.py", "src/db/conn.py", 1),
        ("src/domain/order.py", "src/db/conn.py", 2),
    ]
    graph = {
        "index_hash": "sha256:" + "2" * 64,
        "files": [
            {"path": p, "language": "Python"}
            for p in ("src/api/orders.py", "src/db/conn.py", "src/domain/order.py")
        ],
        "edges": [{"from": a, "to": b, "references": n} for a, b, n in edges],
        "symbols": [],
    }
    written = {**baseline.summarize(graph), "repo": "github.com/acme/api", "commit": repo.head()}
    baseline.write(written, baseline.default_out(repo.root))
    shown = call(server, "agatha_repo_summary")
    assert shown["stale"] is False
    candidates = shown["candidate_rules"]
    assert candidates == baseline.candidate_rules(written)
    assert candidates[0]["rule"] == {
        "kind": "layers", "order": ["src/api/**", "src/domain/**", "src/db/**"],
    }  # fmt: skip

    # What the prompt asks for, one decision per rule kept.
    ids = []
    for candidate in candidates:
        proposed = call(
            server,
            "agatha_propose_decision",
            {
                "subject": candidate["subject"],
                "alternatives": [
                    {"title": "Enforce it", "rule": candidate["rule"]},
                    "Do not enforce it",
                ],
                "recommended": 0,
                "rationale": candidate["rationale"],
                "files": candidate["files"],
            },
        )
        assert proposed["status"] == "valid"
        ids.append(proposed["id"])
    with gateway().node() as node:
        doc = node.state().doc
    items = {i["subject"]: i for i in inbox.items_of(doc, "p_luis") if i["kind"] == "decision"}
    assert set(items) == set(ids)
    for decision, candidate in zip(ids, candidates, strict=True):
        assert items[decision]["entity"]["subject"] == candidate["subject"]
        assert doc["rules"][decision]["in_force"] is False
