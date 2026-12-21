"""Organizations and projects (spec section 6, "Organizations and projects"; phase 9).

The vectors cover the rules; these tests cover the migration of an existing team log
(docs/specs/08-organizations-and-projects.md, "Migration of `tm_example`"): the log
plus `team.organization_set` projects the same state, with `organization` added.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from agatha_core.ids import compute_id
from agatha_core.projection import project
from agatha_core.store import SQLiteEventStore
from agatha_core.validate import Status
from testkit import log_builder

ORG = "org_example"
PROJECT_EVENT = "sha256:" + "7" * 64
API = "github.com/agathaos-dev/agathaos"


def without_organization(doc: dict[str, Any]) -> dict[str, Any]:
    """The state but for what linking to an organization changes: the team's
    `organization` and `project_event`, and the event count and head."""
    out = {k: v for k, v in doc.items() if k not in ("at", "events")}
    out["team"] = {
        k: v for k, v in doc["team"].items() if k not in ("organization", "project_event")
    }
    return out


def a_team_log() -> Any:
    log = log_builder.LogBuilder(team="tm_example")
    log.create_team("p_luis", "agathaOS")
    log.grant("p_luis", "p_luis", "decider")
    log.grant("p_luis", "p_luis", "dev")
    log.register_node_key("p_luis", "k_luis_mac")
    log.onboard("p_luis", "p_ana", ["dev"], node_key="k_ana_mac")
    initiative = log.emit(
        "initiative.created",
        log.person("p_luis"),
        {"title": "Hosted MVP", "repos": [API], "priority": 1},
    )["id"]
    task = log.emit(
        "task.created", log.person("p_luis"), {"initiative": initiative, "title": "Phase 9"}
    )["id"]
    log.emit("session.started", log.agent("p_ana"), {"task": task, "trace_level": 2})
    log.emit(
        "decision.proposed",
        log.agent("p_ana"),
        {
            "subject": "Log per project",
            "alternatives": ["per project", "per organization"],
            "recommended": 0,
            "scope": "team",
            "anchors": [],
        },
    )
    return log


def test_linking_a_team_log_to_an_organization_changes_only_its_organization() -> None:
    log = a_team_log()
    before = project(log.events).as_dict()
    log.emit(
        "team.organization_set",
        log.person("p_luis"),
        {"organization": ORG, "project_event": PROJECT_EVENT},
    )
    store = SQLiteEventStore(":memory:")
    for event in log.events:
        assert store.append(event).status is Status.VALID
    after = project(store.valid_events()).as_dict()

    assert after["invalid_by_authority"] == []
    assert after["team"]["organization"] == ORG
    assert after["team"]["project_event"] == PROJECT_EVENT
    assert "organization" not in before["team"]
    assert without_organization(after) == without_organization(before)


# The live log of tm_example: run with AGATHA_MIGRATION_LOG=<log clone>/events. Its
# admin's passkey is not here, so the migration event reuses the signature of the log's
# last event by that admin: the projection checks the key and the origin of a signature,
# which the store verifies on receipt (spec section 8). Test-only.
LIVE_LOG = os.environ.get("AGATHA_MIGRATION_LOG")


@pytest.mark.skipif(LIVE_LOG is None, reason="AGATHA_MIGRATION_LOG not set")
def test_the_live_log_plus_migration_projects_the_same_state() -> None:
    assert LIVE_LOG is not None
    events = [json.loads(p.read_text()) for p in sorted(Path(LIVE_LOG).glob("*/*.json"))]
    before = project(events).as_dict()
    admin = before["team"]["created_by"]
    signed = [
        e
        for e in events
        if e["actor"] == {"kind": "person", "person": admin}
        and e["signature"]["scheme"] == "webauthn-es256"
    ]
    last = max(signed, key=lambda e: (e["clock"]["ms"], e["clock"]["c"]))
    heads = sorted(set(e["id"] for e in events) - {p for e in events for p in e["parents"]})
    newest = max(e["clock"]["ms"] for e in events)
    migration: dict[str, Any] = {
        "format": "agatha/v0",
        "team": before["team"]["id"],
        "type": "team.organization_set",
        "actor": {"kind": "person", "person": admin},
        "clock": {"ms": newest + 1, "c": 0, "node": last["clock"]["node"]},
        "parents": heads,
        "data": {"organization": ORG, "project_event": PROJECT_EVENT},
    }
    migration["id"] = compute_id(migration)
    migration["signature"] = last["signature"]
    after = project([*events, migration]).as_dict()

    assert after["team"]["organization"] == ORG
    assert migration["id"] not in {i["event"] for i in after["invalid_by_authority"]}
    assert without_organization(after) == without_organization(before)
