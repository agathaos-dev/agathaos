"""Structural check (spec section 8): vectors, reason codes, webauthn person events."""

import hashlib
from collections.abc import Callable
from typing import Any

import pytest
from agatha_core.crypto import assertion_origin, sign_ed25519
from agatha_core.encoding import b64url_encode
from agatha_core.ids import compute_id
from agatha_core.order import is_ancestor
from agatha_core.validate import (
    KeyInfo,
    Reason,
    Status,
    check_structure,
    invitation_problem,
    keys_declared_by,
)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from testkit import load_vector, log_builder, vector_keys

STRUCT = load_vector("structural.json")
KEYS = vector_keys(STRUCT["keys"])
BY_ID = {e["id"]: e for e in STRUCT["events"]}

# Reason codes of the reference's reasons, as used by the vectors.
VECTOR_CODES = {
    "": Reason.NONE,
    "waiting for parents": Reason.PARENTS_MISSING,
    "scheme ed25519 not allowed for person": Reason.SCHEME_NOT_ALLOWED,
    "key class node cannot sign person events": Reason.KEY_CLASS_MISMATCH,
    "key class encryption cannot sign agent events": Reason.KEY_CLASS_MISMATCH,
    "id does not match canonical body": Reason.ID_MISMATCH,
    "bad signature": Reason.BAD_SIGNATURE,
    "clock earlier than parent": Reason.CLOCK_BEFORE_PARENT,
    "actor kind agent not allowed for delivery.observed": Reason.ACTOR_KIND_NOT_ALLOWED,
    "actor kind system not allowed for task.created": Reason.ACTOR_KIND_NOT_ALLOWED,
    "data missing reason": Reason.DATA_FIELD_MISSING,
    "parents must be sorted and distinct": Reason.PARENTS_NOT_SORTED,
    "unknown key": Reason.UNKNOWN_KEY,
    "envelope invalid: team: must be org_ followed by lowercase letters, digits, _ or -": (
        Reason.ENVELOPE_INVALID
    ),
    "data invalid: organization: must be org_ followed by lowercase letters, digits, _ or -": (
        Reason.DATA_INVALID
    ),
    "data invalid: project_event: must be an event id": Reason.DATA_INVALID,
    "data invalid: repos: must be sorted and without repeats": Reason.DATA_INVALID,
    "data invalid: repos: must be a non-empty list of repos": Reason.DATA_INVALID,
    "data invalid: replicates: must be an object with exactly organization and event": (
        Reason.DATA_INVALID
    ),
    "data invalid: replicates: event must be an event id": Reason.DATA_INVALID,
    "data invalid: rule: to is missing": Reason.DATA_INVALID,
    "data invalid: rule: op must be one of <, <=, ==, !=, >=, >": Reason.DATA_INVALID,
    "data invalid: alternatives.1.rule: order must be a non-empty list of non-empty strings": (
        Reason.DATA_INVALID
    ),
    "data invalid: alternatives.1.rule: not with data.rule, the rule of every alternative": (
        Reason.DATA_INVALID
    ),
    "data invalid: rule: workflow must be a non-empty string": Reason.DATA_INVALID,
    "data invalid: anchors.0: line must be an integer of at least 1": Reason.DATA_INVALID,
    "data invalid: refs.1: line must be an integer of at least 1": Reason.DATA_INVALID,
    "data invalid: merged_at: must be a UTC time YYYY-MM-DDTHH:MM:SSZ": Reason.DATA_INVALID,
    "data invalid: reviewer: must be a non-empty string": Reason.DATA_INVALID,
    "data invalid: changed_files: must be an integer of at least 0": Reason.DATA_INVALID,
    "data invalid: implements: must be sorted and without repeats": Reason.DATA_INVALID,
    "data invalid: changes: unknown field priority": Reason.DATA_INVALID,
    "data invalid: changes: title must be a non-empty string": Reason.DATA_INVALID,
    "data invalid: changes: implements must be a list of event ids": Reason.DATA_INVALID,
    "data invalid: returns_to: must be an event id": Reason.DATA_INVALID,
    "actor kind agent not allowed for task.updated": Reason.ACTOR_KIND_NOT_ALLOWED,
    "data invalid: tasks: must be without repeats": Reason.DATA_INVALID,
    "data invalid: basis: algorithm must be a non-empty string": Reason.DATA_INVALID,
    "data invalid: basis: events must be a non-empty list of event ids": Reason.DATA_INVALID,
    "data invalid: basis: events must be sorted and without repeats": Reason.DATA_INVALID,
    "actor kind agent not allowed for proposal.dismissed": Reason.ACTOR_KIND_NOT_ALLOWED,
    "data invalid: proposals: must be sorted and without repeats": Reason.DATA_INVALID,
    "data invalid: proposals: must hold 2 to 256 event ids": Reason.DATA_INVALID,
    "data invalid: proposals: must be a list of event ids": Reason.DATA_INVALID,
    "data invalid: proposal: only one of proposal, proposals": Reason.DATA_INVALID,
    "data missing proposal": Reason.DATA_FIELD_MISSING,
    "data invalid: origin: must be http:// or https://, a lowercase host and an optional port": (
        Reason.DATA_INVALID
    ),
    "data invalid: rp_id: must be a lowercase domain name with at least two labels, "
    "no scheme or port": Reason.DATA_INVALID,
}


def scenario_keys(event: dict[str, Any], known: dict[str, Any]) -> dict[str, list[KeyInfo]]:
    """The vector's keys plus those registered by known ancestors, as the store selects them."""
    keys = {k: list(v) for k, v in KEYS.items()}
    for registration in known.values():
        if is_ancestor(registration["id"], event, known.get):
            for key_id, info in keys_declared_by(registration).items():
                keys.setdefault(key_id, []).append(info)
    return keys


def test_chain_events_are_valid_in_order() -> None:
    known: dict[str, dict[str, Any]] = {}
    for event_id in load_vector("ordering.json")["expected_order"]:
        verdict = check_structure(BY_ID[event_id], known, KEYS)
        assert verdict.status is Status.VALID, (event_id, verdict)
        known[event_id] = BY_ID[event_id]


@pytest.mark.parametrize("sc", STRUCT["scenarios"], ids=lambda s: s["name"])
def test_structural_scenarios(sc: dict[str, Any]) -> None:
    known = {i: BY_ID[i] for i in sc["known"]}
    verdict = check_structure(sc["event"], known, scenario_keys(sc["event"], known))
    assert verdict.status == sc["expected_status"]
    assert verdict.message == sc["expected_reason"]
    assert verdict.code is VECTOR_CODES[sc["expected_reason"]]


def test_pending_lists_missing_parents() -> None:
    sc = next(s for s in STRUCT["scenarios"] if s["name"] == "missing_parent_pending")
    verdict = check_structure(sc["event"], {}, KEYS)
    assert verdict.missing == tuple(sc["event"]["parents"])


# --------------------------------------------------------------------------
# Every reason code, from a well-formed base event
# --------------------------------------------------------------------------

ROOT_EVENT = BY_ID[load_vector("ordering.json")["expected_order"][0]]
CHILD = next(s for s in STRUCT["scenarios"] if s["name"] == "valid_child")["event"]
KNOWN = {ROOT_EVENT["id"]: ROOT_EVENT}


def rehash(event: dict[str, Any]) -> dict[str, Any]:
    out = dict(event)
    out["id"] = compute_id(out)
    return out


def mutate(change: Callable[[dict[str, Any]], None], fix_id: bool = True) -> dict[str, Any]:
    event: dict[str, Any] = {k: (dict(v) if isinstance(v, dict) else v) for k, v in CHILD.items()}
    change(event)
    return rehash(event) if fix_id else event


def code_of(event: Any, known: dict[str, Any] | None = None) -> Reason:
    return check_structure(event, KNOWN if known is None else known, KEYS).code


def test_base_child_is_valid() -> None:
    assert code_of(CHILD) is Reason.NONE


def test_pr_closed_is_a_delivery_kind() -> None:
    seed = hashlib.sha256(b"agatha-test-key:node:n_ci").digest()  # k_ci in gen_vectors.py
    event = mutate(lambda e: e["data"].update(kind="pr_closed"))
    signed = sign_ed25519(event, Ed25519PrivateKey.from_private_bytes(seed), "k_ci")
    assert code_of(signed) is Reason.NONE


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda e: e.pop("team"), Reason.MISSING_FIELD),
        (lambda e: e.update(format="agatha/v1"), Reason.UNKNOWN_FORMAT),
        (lambda e: e.update(actor="system"), Reason.ENVELOPE_INVALID),
        (lambda e: e.update(parents="none"), Reason.ENVELOPE_INVALID),
        (lambda e: e.update(type="delivery.teleported"), Reason.UNKNOWN_TYPE),
        (lambda e: e.update(actor={"kind": "robot"}), Reason.UNKNOWN_ACTOR_KIND),
        (lambda e: e.update(actor={"kind": "system", "node": "n_ci"}), Reason.ACTOR_FIELD_MISSING),
        (lambda e: e.update(clock={"ms": 1, "c": -1, "node": "n"}), Reason.ENVELOPE_INVALID),
        (lambda e: e.update(extra=1), Reason.ENVELOPE_INVALID),
        (lambda e: e.update(parents=[CHILD["parents"][0]] * 2), Reason.PARENTS_NOT_SORTED),
        (lambda e: e["data"].update(kind="pr_reopened"), Reason.DATA_INVALID),
        (
            lambda e: e.update(signature=dict(CHILD["signature"], scheme="webauthn-es256")),
            Reason.SCHEME_NOT_ALLOWED,
        ),
        (
            lambda e: e.update(signature=dict(CHILD["signature"], key="k_nobody")),
            Reason.UNKNOWN_KEY,
        ),
        (
            lambda e: e.update(clock=dict(CHILD["clock"], ms=ROOT_EVENT["clock"]["ms"] - 1)),
            Reason.BAD_SIGNATURE,  # the signature no longer matches the new id
        ),
    ],
)
def test_reason_codes(change: Callable[[dict[str, Any]], None], code: Reason) -> None:
    assert code_of(mutate(change)) is code


def test_float_is_not_canonical() -> None:
    event = mutate(lambda e: e["data"].update(ref=1.5), fix_id=False)
    verdict = check_structure(event, KNOWN, KEYS)
    assert verdict.code is Reason.NOT_CANONICAL
    assert verdict.message == "$.data.ref: non-integer numbers are not allowed"


def test_not_an_object() -> None:
    assert code_of([]) is Reason.ENVELOPE_INVALID


def test_missing_parents_wait_before_any_key_check() -> None:
    event = mutate(lambda e: e.update(signature=dict(CHILD["signature"], key="k_nobody")))
    verdict = check_structure(event, {}, KEYS)
    assert verdict.status is Status.PENDING


# --------------------------------------------------------------------------
# Person events with webauthn-es256 and keys declared by events
# --------------------------------------------------------------------------


def team_log() -> Any:
    log = log_builder.LogBuilder()
    log.create_team("p_luis")
    log.register_node_key("p_luis", "k_luis_mac")
    return log


def history_keys(events: list[dict[str, Any]]) -> dict[str, list[KeyInfo]]:
    keys: dict[str, list[KeyInfo]] = {}
    for event in events:
        for key_id, info in keys_declared_by(event).items():
            keys.setdefault(key_id, []).append(info)
    return keys


def check_in_log(event: dict[str, Any], events: list[dict[str, Any]]) -> Any:
    known = {e["id"]: e for e in events}
    origins = [
        o for e in events if e["type"] == "team.created" for o in e["data"]["webauthn_origins"]
    ] + [e["data"]["origin"] for e in events if e["type"] == "team.origin_added"]
    return check_structure(event, known, history_keys(events), origins)


def test_team_created_is_signed_by_its_initial_key() -> None:
    log = team_log()
    team = log.events[0]
    assert check_structure(team, {}, {}).status is Status.VALID
    assert keys_declared_by(team)["k_luis_passkey"].key_class == "presence"


def test_person_and_agent_events_valid_in_log() -> None:
    log = team_log()
    log.emit("person.added", log.person("p_luis"), {"person": "p_ana", "name": "Ana"})
    log.emit("signal.raised", log.agent("p_luis"), {"severity": 1, "reason": "x", "anchors": []})
    for i, event in enumerate(log.events):
        assert check_in_log(event, log.events[:i]).status is Status.VALID, event["type"]


@pytest.mark.parametrize(
    ("options", "code"),
    [
        ({"flags": 0x01}, Reason.WEBAUTHN_USER_VERIFIED),
        ({"flags": 0x04}, Reason.WEBAUTHN_USER_PRESENT),
        ({"origin": "http://localhost:9"}, Reason.WEBAUTHN_ORIGIN),
    ],
)
def test_person_event_assertion_failures(options: dict[str, Any], code: Reason) -> None:
    log = team_log()
    event = log.emit(
        "person.added",
        log.person("p_luis"),
        {"person": "p_ana", "name": "Ana"},
        signature_options=options,
    )
    assert check_in_log(event, log.events[:-1]).code is code


APP = "https://app.agatha.example"


def test_an_added_origin_signs_with_a_passkey_of_its_host() -> None:
    log = team_log()
    log.add_origin("p_luis", APP)
    log.register_presence_key("p_luis", "p_luis", "k_luis_app", origin=APP)
    at_app = log.emit(
        "person.added", log.person("p_luis"), {"person": "p_ana", "name": "Ana"}, key="k_luis_app"
    )
    at_localhost = log.emit(
        "person.added", log.person("p_luis"), {"person": "p_bob", "name": "Bob"}
    )
    for i, event in enumerate(log.events):
        assert check_in_log(event, log.events[:i]).status is Status.VALID, event["type"]
    without = [e for e in log.events[:-2] if e["type"] != "team.origin_added"]
    assert check_in_log(at_app, without).code is Reason.WEBAUTHN_ORIGIN
    assert assertion_origin(at_app["signature"]) == APP
    assert assertion_origin(at_localhost["signature"]) == log.origin


def test_the_rp_id_of_an_added_origin_is_its_host_never_a_parent_domain() -> None:
    log = team_log()
    log.add_origin("p_luis", APP)
    log.register_presence_key("p_luis", "p_luis", "k_luis_app", origin=APP)
    event = log.emit(
        "person.added",
        log.person("p_luis"),
        {"person": "p_ana", "name": "Ana"},
        key="k_luis_app",
        signature_options={"rp_id": "agatha.example"},
    )
    assert check_in_log(event, log.events[:-1]).code is Reason.WEBAUTHN_RP_ID


@pytest.mark.parametrize(
    "origin",
    [
        "https://app.agatha.example/",
        "https://app.agatha.example/sign",
        "https://APP.agatha.example",
        "app.agatha.example",
        "ftp://app.agatha.example",
        "https://app.agatha.example:99999",
        "https://app.agatha.example?x=1",
        "https://user@app.agatha.example",
        "",
    ],
)
def test_an_added_origin_has_the_form_of_a_webauthn_origin(origin: str) -> None:
    log = team_log()
    event = log.add_origin("p_luis", origin)
    assert check_in_log(event, log.events[:-1]).code is Reason.DATA_INVALID


@pytest.mark.parametrize(
    "origin",
    ["https://app.agatha.example", "https://app.agatha.example:8443", "http://localhost:5173"],
)
def test_well_formed_origins(origin: str) -> None:
    log = team_log()
    event = log.add_origin("p_luis", origin)
    assert check_in_log(event, log.events[:-1]).status is Status.VALID


def test_team_created_without_uv_is_invalid() -> None:
    log = log_builder.LogBuilder()
    key = log.new_authenticator("p_luis")
    team = log.emit(
        "team.created",
        log.person("p_luis"),
        {
            "name": "T",
            "webauthn_origins": [log.origin],
            "initial_key": {"key": key, "public_key": log.authenticators[key].public_key_b64url()},
        },
        parents=[],
        signature_options={"flags": 0x01},
    )
    assert check_structure(team, {}, {}).code is Reason.WEBAUTHN_USER_VERIFIED


def test_registered_public_key_must_have_its_class_length() -> None:
    log = team_log()
    event = log.emit(
        "key.registered",
        log.person("p_luis"),
        {
            "key": "k_short",
            "key_class": "node",
            "person": "p_luis",
            "public_key": b64url_encode(b"\x01" * 31),
        },
    )
    verdict = check_in_log(event, log.events[:-1])
    assert verdict.code is Reason.DATA_INVALID
    assert "public_key" in verdict.message


@pytest.mark.parametrize(("length", "status"), [(32, Status.VALID), (31, Status.INVALID)])
def test_encryption_key_registration(length: int, status: Status) -> None:
    """An X25519 public key of a node, registered by its person: 32 raw bytes."""
    log = team_log()
    event = log.emit(
        "key.registered",
        log.person("p_luis"),
        {
            "key": "k_luis_mac_x25519",
            "key_class": "encryption",
            "person": "p_luis",
            "public_key": b64url_encode(b"\x09" * length),
            "node": "n_luis_mac",
        },
    )
    verdict = check_in_log(event, log.events[:-1])
    assert verdict.status is status
    if status is Status.INVALID:
        assert verdict.code is Reason.DATA_INVALID
    assert keys_declared_by(event)["k_luis_mac_x25519"].key_class == "encryption"


def test_agent_event_signed_with_presence_key_is_rejected() -> None:
    log = team_log()
    event = log.emit(
        "signal.raised",
        log.agent("p_luis"),
        {"severity": 1, "reason": "x", "anchors": []},
        key="k_luis_mac",
    )
    tampered = dict(event, signature=dict(event["signature"], key="k_luis_passkey"))
    assert check_in_log(tampered, log.events[:-1]).code is Reason.KEY_CLASS_MISMATCH


# --------------------------------------------------------------------------
# Batch signatures (webauthn-es256-batch)


def signal(log: Any, **kw: Any) -> Any:
    # The event itself: a batch sets its signature when the batch ends.
    return log.emit(
        "signal.raised", log.person("p_luis"), {"severity": 1, "reason": "x", "anchors": []}, **kw
    )


def test_chained_batch_is_valid_in_log() -> None:
    log = team_log()
    with log.emit_batch() as batch:
        first = signal(log)
        second = signal(log)
    assert second["parents"] == [first["id"]]
    assert first["signature"]["batch"] == sorted([first["id"], second["id"]])
    assert first["signature"]["scheme"] == "webauthn-es256-batch"
    for i, event in enumerate(log.events):
        assert check_in_log(event, log.events[:i]).status is Status.VALID, event["type"]
    assert [e["signature"] for e in batch] == [first["signature"], second["signature"]]


def test_batch_event_verifies_without_the_rest_of_its_batch() -> None:
    log = team_log()
    history = list(log.events)
    with log.emit_batch() as batch:
        for _ in range(3):
            signal(log, parents=log.heads() if not batch else batch[0]["parents"])
    for event in batch:
        assert check_in_log(event, history).status is Status.VALID


def test_withheld_events_leave_the_log() -> None:
    log = team_log()
    with log.emit_batch(withhold=1) as batch:
        signal(log)
        signal(log)
    assert batch[0] in log.events and batch[1] not in log.events
    assert check_in_log(batch[0], log.events[:-1]).status is Status.VALID


ACCESS = {
    "key.revoked": {"key": "k_luis_mac"},
    "role.revoked": {"person": "p_luis", "role": "decider", "scope": "team"},
    "team.origin_added": {"origin": "https://app.agatha.example"},
}


@pytest.mark.parametrize("type_", sorted(ACCESS))
def test_batch_never_signs_access_control(type_: str) -> None:
    log = team_log()
    with log.emit_batch():
        event = log.emit(type_, log.person("p_luis"), ACCESS[type_])
        signal(log)
    verdict = check_in_log(event, log.events[:2])
    assert verdict.code is Reason.SCHEME_NOT_ALLOWED
    assert verdict.message == f"scheme webauthn-es256-batch not allowed for {type_}"


def test_excluded_type_is_invalid_before_its_parents_are_known() -> None:
    log = team_log()
    with log.emit_batch():
        event = log.emit("role.revoked", log.person("p_luis"), ACCESS["role.revoked"])
        signal(log)
    assert check_structure(event, {}, {}).code is Reason.SCHEME_NOT_ALLOWED


# Invitation batches (spec section 3, decision e8b629c5): one person.added and that
# person's role.granted events under one assertion.


def invite(log: Any, person: str, roles: list[str], grantee: str | None = None) -> list[Any]:
    with log.emit_batch() as batch:
        log.add_person("p_luis", person)
        for role in roles:
            log.grant("p_luis", grantee or person, role)
    return list(batch)


def test_invitation_batch_is_valid_event_by_event() -> None:
    log = team_log()
    history = list(log.events)
    batch = invite(log, "p_ana", ["dev", "decider"])
    assert batch[1]["parents"] == [batch[0]["id"]] and batch[2]["parents"] == [batch[1]["id"]]
    for n, event in enumerate(batch):
        assert check_in_log(event, history + batch[:n]).status is Status.VALID


def test_invitation_role_of_another_person_is_invalid() -> None:
    log = team_log()
    history = list(log.events)
    added, granted = invite(log, "p_ana", ["dev"], grantee="p_luis")
    assert check_in_log(added, history).status is Status.VALID
    verdict = check_in_log(granted, [*history, added])
    assert verdict.code is Reason.BATCH_SHAPE
    assert "role.granted of p_luis" in verdict.message


def test_invitation_with_two_person_added_is_invalid() -> None:
    log = team_log()
    history = list(log.events)
    with log.emit_batch() as batch:
        log.add_person("p_luis", "p_ana")
        log.add_person("p_luis", "p_bea")
    assert check_in_log(batch[1], [*history, batch[0]]).code is Reason.BATCH_SHAPE


def test_invitation_role_granted_needs_its_person_added_in_the_batch() -> None:
    log = team_log()
    history = list(log.events)
    log.add_person("p_luis", "p_ana")  # signed alone, before the batch
    with log.emit_batch() as batch:
        log.grant("p_luis", "p_ana", "dev")
        log.grant("p_luis", "p_ana", "decider")
    verdict = check_in_log(batch[0], [*history, log.events[len(history)]])
    assert verdict.code is Reason.BATCH_SHAPE


def test_invitation_problem_names_the_shape() -> None:
    log = team_log()
    ana = invite(log, "p_ana", ["dev"])
    assert invitation_problem(ana) is None
    assert invitation_problem(ana[1:]) == "an invitation batch holds exactly one person.added"
    other = invite(log, "p_bea", ["dev"])
    assert invitation_problem([ana[0], other[1]]) is not None
    assert (
        invitation_problem([*ana, signal(log)]) == "signal.raised does not join an invitation batch"
    )


Change = Callable[[dict[str, Any], str, str], None]  # signature, event id, other id


def batch_event(change: Change) -> dict[str, Any]:
    log = team_log()
    with log.emit_batch() as batch:
        signal(log)
        signal(log)
    event = dict(batch[0], signature=dict(batch[0]["signature"]))
    change(event["signature"], batch[0]["id"], batch[1]["id"])
    return event


MANY = [f"sha256:{n:064x}" for n in range(32)]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s, me, other: s.pop("batch"), "required with webauthn-es256-batch"),
        (lambda s, me, other: s.update(scheme="webauthn-es256"), "only with webauthn-es256-batch"),
        (lambda s, me, other: s.update(batch=sorted([me, other])[::-1]), "without repeats"),
        (lambda s, me, other: s.update(batch=[me, me]), "sorted and without repeats"),
        (lambda s, me, other: s.update(batch=[me]), "2 to 32 event ids"),
        (lambda s, me, other: s.update(batch=sorted([me, *MANY])), "2 to 32 event ids"),
        (lambda s, me, other: s.update(batch=[MANY[0], MANY[1]]), "the event's id"),
        (lambda s, me, other: s.update(batch=[me, "sha256:x"]), "batch.1"),
    ],
)
def test_malformed_batch_is_an_invalid_envelope(change: Change, message: str) -> None:
    verdict = check_structure(batch_event(change), {}, {})
    assert verdict.code is Reason.ENVELOPE_INVALID
    assert message in verdict.message


def test_batch_signed_with_a_node_key_is_rejected() -> None:
    event = batch_event(lambda s, me, other: s.update(key="k_luis_mac"))
    log = team_log()
    assert check_in_log(event, log.events).code is Reason.KEY_CLASS_MISMATCH


def test_agent_event_cannot_be_batch_signed() -> None:
    log = team_log()
    agent = log.emit(
        "signal.raised", log.agent("p_luis"), {"severity": 1, "reason": "x", "anchors": []}
    )
    person = signal(log)
    batch = sorted([agent["id"], person["id"]])
    signature = log.authenticators["k_luis_passkey"].batch_signature_for(batch, "k_luis_passkey")
    verdict = check_in_log(dict(agent, signature=signature), log.events[:2])
    assert verdict.code is Reason.SCHEME_NOT_ALLOWED
