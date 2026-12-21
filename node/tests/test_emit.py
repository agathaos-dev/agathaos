from pathlib import Path

import pytest
from agatha_core.catalog import CATALOG
from agatha_core.projection import project
from agatha_core.store import SQLiteEventStore
from agatha_core.validate import Status
from agatha_node.config import Home
from agatha_node.emit import EmitRefused, Emitter, allowed_types, check_draft
from nodekit import T0, Team

# CLAUDE.md, invariant 5: no agent-facing path emits these.
DECIDING_TYPES = {
    "decision.signed",
    "decision.superseded",
    "queue.confirmed",
    "dependency.confirmed",
    "role.granted",
    "role.revoked",
    "key.registered",
    "key.revoked",
    # Organizations and projects (spec section 6): access and structure, persons only.
    "organization.created",
    "project.created",
    "project.repo_added",
    "project.repo_removed",
    "project.archived",
    "team.organization_set",
    "repo.linked",
    "repo.unlinked",
}


def test_every_catalog_type_is_allowed_exactly_for_its_node_actor_kinds() -> None:
    for name, spec in CATALOG.types.items():
        for kind in ("agent", "system", "person"):
            actor = {"kind": kind, "person": "p_a", "node": "n_a", "tool": "codex"}
            if kind != "person" and kind in spec.actors:
                check_draft(name, actor)
                assert name in allowed_types(kind)
            else:
                with pytest.raises(EmitRefused):
                    check_draft(name, actor)
                assert name not in allowed_types(kind)


def test_person_only_and_deciding_types_are_never_emittable() -> None:
    emittable = allowed_types("agent") | allowed_types("system")
    person_only = {n for n, s in CATALOG.types.items() if set(s.actors) == {"person"}}
    assert DECIDING_TYPES <= person_only
    assert not emittable & person_only
    assert allowed_types("person") == frozenset()
    with pytest.raises(EmitRefused, match="unknown"):
        check_draft("decision.forced", {"kind": "agent"})


@pytest.fixture
def setup(tmp_path: Path) -> tuple[SQLiteEventStore, Emitter, Team]:
    home = Home(tmp_path)
    config = home.init("n_luis_mac")
    store = SQLiteEventStore(":memory:")
    team = Team()
    team.create(store)
    team.submit(
        store,
        "key.registered",
        {
            "key": config.key,
            "key_class": "node",
            "person": "p_luis",
            "public_key": home.public_key(config),
            "node": config.node,
        },
    )
    clock = iter(range(T0 + 100_000, T0 + 10_000_000, 1000))
    key = home.private_key(config)
    emitter = Emitter(store, "tm_test", config.node, config.key, key, "p_luis", lambda: next(clock))
    return store, emitter, team


def test_agent_and_system_events_are_valid_on_top_of_the_heads(
    setup: tuple[SQLiteEventStore, Emitter, Team],
) -> None:
    store, emitter, team = setup
    initiative = team.initiative(store, ["github.com/acme/api"])
    task = team.task(store, initiative)
    heads = store.heads()
    session, result = emitter.emit(
        "session.started", emitter.agent_actor("claude-code"), {"task": task, "trace_level": 2}
    )
    assert result.status is Status.VALID
    assert session["parents"] == heads
    assert session["clock"]["node"] == "n_luis_mac"
    assert session["signature"]["key"] == "k_luis_mac"
    delivery, result = emitter.emit(
        "delivery.observed",
        emitter.system_actor("git"),
        {
            "kind": "commit",
            "repo": "github.com/acme/api",
            "ref": "a" * 40,
            "anchors": [{"kind": "commit", "repo": "github.com/acme/api", "sha": "a" * 40}],
            "session": session["id"],
        },
    )
    assert result.status is Status.VALID
    assert delivery["parents"] == [session["id"]]
    state = project(store.valid_events()).as_dict()
    assert state["invalid_by_authority"] == []
    assert state["tasks"][task]["state"] == "in_progress"


def test_clock_never_goes_back_behind_parents(
    setup: tuple[SQLiteEventStore, Emitter, Team],
) -> None:
    store, emitter, _ = setup
    late = Emitter(
        store, emitter.team, emitter.node, emitter.key_id, emitter._key, "p_luis", lambda: 0
    )
    data = {"severity": 1, "reason": "r", "anchors": []}
    signal, result = late.emit("signal.raised", late.agent_actor("codex"), data)
    assert result.status is Status.VALID
    parent = store.get(signal["parents"][0])
    assert parent is not None and parent.event is not None
    assert signal["clock"]["ms"] == parent.event["clock"]["ms"]
    assert signal["clock"]["c"] == parent.event["clock"]["c"] + 1


@pytest.mark.parametrize("type_", sorted(DECIDING_TYPES))
def test_emitter_refuses_deciding_types_for_any_actor(
    setup: tuple[SQLiteEventStore, Emitter, Team], type_: str
) -> None:
    store, emitter, _ = setup
    before = len(store)
    for actor in (
        emitter.agent_actor("claude-code"),
        emitter.system_actor("git"),
        {"kind": "person", "person": "p_luis"},
    ):
        with pytest.raises(EmitRefused):
            emitter.emit(type_, actor, {})
    assert len(store) == before


def test_emitter_signs_only_for_its_person_and_node(
    setup: tuple[SQLiteEventStore, Emitter, Team],
) -> None:
    _, emitter, _ = setup
    data = {"severity": 1, "reason": "r", "anchors": []}
    with pytest.raises(EmitRefused, match="person"):
        emitter.build("signal.raised", {"kind": "agent", "person": "p_ana", "tool": "codex"}, data)
    with pytest.raises(EmitRefused, match="node"):
        emitter.build("signal.raised", {"kind": "system", "node": "n_other", "source": "x"}, data)
