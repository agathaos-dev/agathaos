"""The packaged catalog equals the spec and exposes typed accessors (decision 0026)."""

import json
from importlib.resources import files
from pathlib import Path

import pytest
from agatha_core.catalog import CATALOG, load_catalog

ROOT = Path(__file__).resolve().parents[2]
SPEC_CATALOG = ROOT / "spec" / "schemas" / "catalog.json"


def test_packaged_catalog_is_byte_identical_to_spec() -> None:
    packaged = files("agatha_core").joinpath("catalog.json").read_bytes()
    assert packaged == SPEC_CATALOG.read_bytes()


def test_load_catalog_returns_the_module_catalog() -> None:
    assert load_catalog() is CATALOG
    assert CATALOG.format == "agatha/v0"


def test_every_type_is_exposed_with_its_rules() -> None:
    raw = json.loads(SPEC_CATALOG.read_text(encoding="utf-8"))
    assert sorted(CATALOG.types) == sorted(raw["types"])
    for name, spec in raw["types"].items():
        typed = CATALOG.type_spec(name)
        assert typed is not None
        assert typed.name == name
        assert list(typed.actors) == spec["actors"]
        assert list(typed.roles) == spec["roles"]
        assert list(typed.data) == spec["data"]


def test_one_of_groups_name_fields_an_event_carries_exactly_one_of() -> None:
    raw = json.loads(SPEC_CATALOG.read_text(encoding="utf-8"))
    for name, spec in raw["types"].items():
        typed = CATALOG.types[name]
        assert [list(group) for group in typed.one_of] == spec.get("one_of", [])
    lists = {name for name, spec in CATALOG.types.items() if spec.one_of}
    assert lists == {"dependency.confirmed", "proposal.dismissed"}
    assert CATALOG.types["dependency.confirmed"].one_of == (("proposal", "proposals"),)


def test_unknown_type_is_none() -> None:
    assert CATALOG.type_spec("task.teleported") is None


def test_actor_kinds() -> None:
    person = CATALOG.actor_kinds["person"]
    assert person.fields == ("kind", "person")
    assert person.schemes == ("webauthn-es256", "webauthn-es256-batch")
    assert person.key_class == "presence"
    agent = CATALOG.actor_kinds["agent"]
    assert agent.optional == ("role",)
    assert agent.key_class == "node"
    assert CATALOG.actor_kinds["system"].fields == ("kind", "node", "source")


@pytest.mark.parametrize(
    ("tool", "valid"),
    [
        ("claude-code", True),
        ("fulcro", True),
        ("other:aider", True),
        ("other:a", True),
        ("other:", False),
        ("other:Aider", False),
        ("other:-x", False),
        ("other:" + "a" * 63, True),
        ("other:" + "a" * 64, False),
        ("gpt", False),
    ],
)
def test_tool_validity(tool: str, valid: bool) -> None:
    assert CATALOG.is_valid_tool(tool) is valid


def test_enums_and_anchors() -> None:
    assert CATALOG.enums["trace_level"] == (1, 2, 3)
    assert CATALOG.enums["delivery.kind"] == (
        "commit",
        "pr_opened",
        "pr_merged",
        "pr_closed",
        "deployment",
    )
    assert CATALOG.anchors["file"] == ("repo", "path", "commit")
    assert CATALOG.roles == ("admin", "decider", "dev", "observer", "client")


def test_only_persons_create_tasks() -> None:
    # Spec question 0004, item 2: connectors propose tasks; a person confirms them.
    assert CATALOG.types["task.created"].actors == ("person",)


def test_rule_kinds_and_their_fields() -> None:
    # Spec section 8, "Rules": the known kinds, checked on receipt (decision 0099).
    assert CATALOG.rules["only_via"] == ("from", "to", "via")
    assert CATALOG.rules["threshold"] == ("source", "metric", "op", "value")
    assert CATALOG.enums["rule.op"] == ("<", "<=", "==", "!=", ">=", ">")
    assert CATALOG.types["rule.retired"].roles == ("admin",)


def test_batch_field_of_access_and_genesis_types() -> None:
    """Spec section 3: genesis and origin types never batch; access types only as replicas,
    and `person.added` and `role.granted` also in an invitation batch."""
    never = {
        "team.created",
        "organization.created",
        "team.origin_added",
        "team.rp_id_added",
        "team.organization_set",
    }
    replicas = {"key.registered", "key.revoked", "role.revoked"}
    invitation = {"person.added", "role.granted"}
    for name, spec in CATALOG.types.items():
        expected: bool | str = True
        if name in never:
            expected = False
        elif name in replicas:
            expected = "replicas"
        elif name in invitation:
            expected = "invitation"
        assert spec.batch == expected, name
