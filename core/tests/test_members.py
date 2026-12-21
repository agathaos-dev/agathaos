"""The Settings view's reads of a State document (decision 0066).

Members with their roles and keys, what a person may sign on them (spec
section 9: persons and roles by an admin, a presence key by its person or an
admin, a revocation by the key's person or an admin), and the warnings shown
before a revocation leaves a person, or the team, without a passkey that signs.
"""

from typing import Any

import pytest
from agatha_core.encoding import b64url_encode
from agatha_core.members import (
    key_actions,
    key_revocation_warnings,
    members,
    person_actions,
    presence_keys,
    role_revocation_warnings,
    role_scopes,
    team_actions,
)
from agatha_core.projection import project
from testkit import log_builder


class Team:
    """p_luis founded it (admin, decider, dev); p_ana is a dev with a node key."""

    def __init__(self) -> None:
        log = log_builder.LogBuilder()
        log.create_team("p_luis")
        log.grant("p_luis", "p_luis", "decider")
        log.grant("p_luis", "p_luis", "dev")
        log.register_node_key("p_luis", "k_luis_mac", node="n_luis_mac")
        log.onboard("p_luis", "p_ana", ["dev"], node_key="k_ana_mac")
        self.log = log
        self.initiative = str(
            log.emit(
                "initiative.created",
                log.person("p_luis"),
                {"title": "Phase 4", "repos": ["github.com/acme/api"], "priority": 1},
            )["id"]
        )

    def emit(self, type_: str, who: str, data: dict[str, Any]) -> dict[str, Any]:
        event: dict[str, Any] = self.log.emit(type_, self.log.person(who), data)
        return event

    def revoke_key(self, who: str, key: str) -> dict[str, Any]:
        return self.emit("key.revoked", who, {"key": key})

    def doc(self) -> dict[str, Any]:
        doc = project(self.log.events).as_dict()
        assert doc["invalid_by_authority"] == []
        return doc


def test_members_lists_persons_with_roles_and_keys() -> None:
    team = Team()
    encryption = b64url_encode(bytes(32))
    team.emit(
        "key.registered",
        "p_luis",
        {
            "key": "k_luis_mac_x25519",
            "key_class": "encryption",
            "person": "p_luis",
            "public_key": encryption,
            "node": "n_luis_mac",
        },
    )
    revoked = team.revoke_key("p_ana", "k_ana_mac")
    doc = team.doc()

    ana, luis = members(doc)
    assert luis["person"] == "p_luis" and luis["name"] == "p_luis"
    assert luis["added_by"] == doc["team"]["event"]
    assert luis["roles"] == {"team": ["admin", "decider", "dev"]}
    assert [(k["key"], k["key_class"], k.get("node"), k["active"]) for k in luis["keys"]] == [
        ("k_luis_passkey", "presence", None, True),
        ("k_luis_mac", "node", "n_luis_mac", True),
        ("k_luis_mac_x25519", "encryption", "n_luis_mac", True),
    ]
    assert ana["name"] == "Ana" and ana["roles"] == {"team": ["dev"]}
    node_key = next(k for k in ana["keys"] if k["key"] == "k_ana_mac")
    assert node_key["active"] is False and node_key["revoked_by"] == revoked["id"]
    assert node_key["registered_by"] == doc["keys"]["k_ana_mac"]["registered_by"]


def test_presence_keys_are_the_active_ones() -> None:
    team = Team()
    team.log.register_presence_key("p_luis", "p_luis", "k_luis_yubikey")
    assert presence_keys(team.doc(), "p_luis") == ["k_luis_passkey", "k_luis_yubikey"]
    team.revoke_key("p_luis", "k_luis_passkey")
    assert presence_keys(team.doc(), "p_luis") == ["k_luis_yubikey"]
    assert presence_keys(team.doc(), "p_nobody") == []


def test_only_an_admin_adds_persons_and_changes_roles() -> None:
    team = Team()
    doc = team.doc()
    assert team_actions(doc, "p_luis") == ["person.added"]
    assert team_actions(doc, "p_ana") == []
    assert role_scopes(doc, "p_luis") == ["team", team.initiative]
    assert role_scopes(doc, "p_ana") == []

    # An initiative's admin manages the roles of that initiative only (spec section 9).
    team.log.grant("p_luis", "p_ana", "admin", team.initiative)
    doc = team.doc()
    assert role_scopes(doc, "p_ana") == [team.initiative]
    assert team_actions(doc, "p_ana") == []


def test_who_registers_a_presence_key() -> None:
    team = Team()
    team.log.add_person("p_luis", "p_bea")
    doc = team.doc()
    # Its person (owner) or a team admin; the first key of a person needs an admin.
    assert person_actions(doc, "p_luis", "p_luis") == ["key.registered"]
    assert person_actions(doc, "p_bea", "p_luis") == ["key.registered"]
    assert person_actions(doc, "p_ana", "p_ana") == ["key.registered"]
    assert person_actions(doc, "p_bea", "p_ana") == []
    assert person_actions(doc, "p_bea", "p_bea") == []  # no passkey yet to sign it with
    with pytest.raises(KeyError):
        person_actions(doc, "p_nobody", "p_luis")

    # An initiative admin is not enough: keys are a team matter.
    team.log.grant("p_luis", "p_ana", "admin", team.initiative)
    assert person_actions(team.doc(), "p_bea", "p_ana") == []


def test_who_revokes_a_key() -> None:
    team = Team()
    doc = team.doc()
    assert key_actions(doc, "k_ana_passkey", "p_ana") == ["key.revoked"]  # its owner
    assert key_actions(doc, "k_ana_mac", "p_luis") == ["key.revoked"]  # an admin
    assert key_actions(doc, "k_luis_passkey", "p_ana") == []
    with pytest.raises(KeyError):
        key_actions(doc, "k_unknown", "p_luis")

    team.revoke_key("p_luis", "k_ana_mac")
    doc = team.doc()
    assert key_actions(doc, "k_ana_mac", "p_luis") == []  # revoked already

    # A person whose passkeys are all revoked signs nothing.
    team.revoke_key("p_ana", "k_ana_passkey")
    doc = team.doc()
    assert key_actions(doc, "k_ana_passkey", "p_ana") == []
    assert person_actions(doc, "p_ana", "p_ana") == []


def test_revoking_the_last_passkey_warns() -> None:
    team = Team()
    doc = team.doc()
    # p_luis is the only admin and decider: losing his passkey locks the team.
    assert key_revocation_warnings(doc, "k_luis_passkey") == [
        "last_presence_key",
        "no_admin_left",
        "no_decider_left",
    ]
    assert key_revocation_warnings(doc, "k_ana_passkey") == ["last_presence_key"]
    assert key_revocation_warnings(doc, "k_luis_mac") == []  # a node key signs no person event

    # With a second passkey, revoking either one leaves him able to sign.
    team.log.register_presence_key("p_luis", "p_luis", "k_luis_yubikey")
    doc = team.doc()
    assert key_revocation_warnings(doc, "k_luis_passkey") == []
    assert key_revocation_warnings(doc, "k_luis_yubikey") == []

    team.revoke_key("p_luis", "k_luis_passkey")
    doc = team.doc()
    assert key_revocation_warnings(doc, "k_luis_yubikey") == [
        "last_presence_key",
        "no_admin_left",
        "no_decider_left",
    ]
    assert key_revocation_warnings(doc, "k_luis_passkey") == []  # revoked already


def test_another_signer_of_a_role_lifts_the_team_warning() -> None:
    team = Team()
    team.log.grant("p_luis", "p_ana", "admin")
    doc = team.doc()
    assert key_revocation_warnings(doc, "k_luis_passkey") == [
        "last_presence_key",
        "no_decider_left",
    ]
    assert key_revocation_warnings(doc, "k_ana_passkey") == ["last_presence_key"]

    # An admin without a passkey that signs does not count.
    team.revoke_key("p_ana", "k_ana_passkey")
    assert key_revocation_warnings(team.doc(), "k_luis_passkey") == [
        "last_presence_key",
        "no_admin_left",
        "no_decider_left",
    ]


def test_revoking_the_last_signer_of_a_role_warns() -> None:
    team = Team()
    doc = team.doc()
    assert role_revocation_warnings(doc, "p_luis", "admin", "team") == ["no_admin_left"]
    assert role_revocation_warnings(doc, "p_luis", "decider", "team") == ["no_decider_left"]
    assert role_revocation_warnings(doc, "p_luis", "dev", "team") == []
    assert role_revocation_warnings(doc, "p_ana", "dev", "team") == []
    assert role_revocation_warnings(doc, "p_luis", "admin", team.initiative) == []

    team.log.grant("p_luis", "p_ana", "decider")
    assert role_revocation_warnings(team.doc(), "p_luis", "decider", "team") == []
