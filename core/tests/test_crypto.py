"""ed25519 and webauthn-es256 verification (spec section 3; W3C WebAuthn L3 section 7.2)."""

import hashlib
import json
from typing import Any

import pytest
from agatha_core.crypto import (
    ed25519_public_key,
    p256_public_key,
    public_key_for,
    rp_id_for_origin,
    sign_ed25519,
    verify_ed25519,
    verify_webauthn_es256,
)
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.ids import batch_challenge, batch_message, compute_id
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from testkit import soft_webauthn as soft

ORIGIN = "http://localhost:7340"
ORIGINS = [ORIGIN, "https://agatha.example.com"]


def person_event(**data: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "format": "agatha/v0",
        "team": "tm_test",
        "type": "decision.signed",
        "actor": {"kind": "person", "person": "p_luis"},
        "clock": {"ms": 1792569600000, "c": 0, "node": "n_luis_mac"},
        "parents": [],
        "data": {"proposal": "sha256:" + "3" * 64, "choice": 0, **data},
    }
    event["id"] = compute_id(event)
    return event


def signed(authenticator: Any, event: dict[str, Any], **options: Any) -> dict[str, Any]:
    return dict(event, signature=authenticator.signature_for(event["id"], "k_luis_key", **options))


@pytest.fixture
def authenticator() -> Any:
    return soft.SoftAuthenticator("p_luis")


def check(event: dict[str, Any], authenticator: Any) -> str | None:
    failure = verify_webauthn_es256(event, p256_public_key(authenticator.public_key_raw()), ORIGINS)
    return None if failure is None else failure.code


def test_valid_assertion(authenticator: Any) -> None:
    assert check(signed(authenticator, person_event()), authenticator) is None


def test_valid_passkey_with_backup_flags(authenticator: Any) -> None:
    flags = soft.FLAG_UP | soft.FLAG_UV | soft.FLAG_BE | soft.FLAG_BS
    assert check(signed(authenticator, person_event(), flags=flags), authenticator) is None


def test_second_origin_accepted(authenticator: Any) -> None:
    event = signed(authenticator, person_event(), origin="https://agatha.example.com")
    assert check(event, authenticator) is None


@pytest.mark.parametrize(
    ("options", "code"),
    [
        ({"flags": soft.FLAG_UP}, "webauthn_user_verified"),
        ({"flags": soft.FLAG_UV}, "webauthn_user_present"),
        ({"flags": soft.FLAG_UP | soft.FLAG_UV | soft.FLAG_BS}, "webauthn_backup_state"),
        ({"type_": "webauthn.create"}, "webauthn_type"),
        ({"origin": "http://localhost:9999"}, "webauthn_origin"),
        ({"origin": "https://evil.example"}, "webauthn_origin"),
        ({"rp_id": "example.com"}, "webauthn_rp_id"),
        ({"cross_origin": True}, "webauthn_cross_origin"),
    ],
)
def test_rejected_assertions(authenticator: Any, options: dict[str, Any], code: str) -> None:
    assert check(signed(authenticator, person_event(), **options), authenticator) == code


def test_challenge_from_another_event_is_rejected(authenticator: Any) -> None:
    other = person_event(choice=1)
    event = person_event()
    event["signature"] = authenticator.signature_for(other["id"], "k_luis_key")
    assert check(event, authenticator) == "webauthn_challenge"


def test_signature_of_another_key_is_rejected(authenticator: Any) -> None:
    event = signed(soft.SoftAuthenticator("p_mallory"), person_event())
    assert check(event, authenticator) == "bad_signature"


def test_tampered_authenticator_data_is_rejected(authenticator: Any) -> None:
    event = signed(authenticator, person_event())
    raw = bytearray(b64url_decode(event["signature"]["authenticator"]))
    raw[-1] ^= 0x01  # signCount
    event["signature"] = dict(event["signature"], authenticator=b64url_encode(bytes(raw)))
    assert check(event, authenticator) == "bad_signature"


def test_tampered_client_data_is_rejected(authenticator: Any) -> None:
    event = signed(authenticator, person_event())
    client = json.loads(b64url_decode(event["signature"]["client"]))
    client["extra"] = "x"
    raw = json.dumps(client, separators=(",", ":")).encode()
    event["signature"] = dict(event["signature"], client=b64url_encode(raw))
    assert check(event, authenticator) == "bad_signature"


@pytest.mark.parametrize(
    "mutation",
    [
        {"authenticator": "not base64!"},
        {"authenticator": b64url_encode(b"short")},
        {"client": b64url_encode(b"not json")},
        {"client": b64url_encode(b"[1]")},
        {"value": "a=="},
    ],
)
def test_malformed_signature_fields(authenticator: Any, mutation: dict[str, str]) -> None:
    event = signed(authenticator, person_event())
    event["signature"] = dict(event["signature"], **mutation)
    assert check(event, authenticator) == "webauthn_malformed"


def test_missing_field_is_malformed(authenticator: Any) -> None:
    event = signed(authenticator, person_event())
    del event["signature"]["client"]
    assert check(event, authenticator) == "webauthn_malformed"


# --------------------------------------------------------------------------
# Batch signatures (webauthn-es256-batch)


def batch_signed(
    authenticator: Any, events: list[dict[str, Any]], **options: Any
) -> list[dict[str, Any]]:
    """Every event with the signature of one assertion over the sorted ids."""
    batch = sorted(e["id"] for e in events)
    signature = authenticator.batch_signature_for(batch, "k_luis_key", **options)
    return [dict(e, signature=dict(signature, batch=list(batch))) for e in events]


def three_events() -> list[dict[str, Any]]:
    return sorted((person_event(choice=n) for n in range(3)), key=lambda e: e["id"])


def test_batch_message_and_challenge() -> None:
    batch = ["sha256:" + "1" * 64, "sha256:" + "2" * 64]
    assert batch_message(batch) == ("agatha/v0:batch:" + ",".join(batch)).encode()
    assert batch_challenge(batch) == hashlib.sha256(batch_message(batch)).digest()


def test_one_batch_assertion_signs_each_event(authenticator: Any) -> None:
    events = batch_signed(authenticator, three_events())
    assert [check(e, authenticator) for e in events] == [None, None, None]
    assert len({e["signature"]["value"] for e in events}) == 1


def test_batch_assertion_covers_the_whole_list(authenticator: Any) -> None:
    first, second, third = three_events()
    event = batch_signed(authenticator, [first, second])[0]
    event["signature"]["batch"] = sorted([first["id"], third["id"]])
    assert check(event, authenticator) == "webauthn_challenge"


def test_batch_and_single_assertions_are_not_interchangeable(authenticator: Any) -> None:
    first, second, _ = three_events()
    single = signed(authenticator, first)["signature"]
    batch = batch_signed(authenticator, [first, second])[0]["signature"]
    as_batch = dict(single, scheme="webauthn-es256-batch", batch=batch["batch"])
    as_single = {k: v for k, v in batch.items() if k != "batch"} | {"scheme": "webauthn-es256"}
    assert check(dict(first, signature=as_batch), authenticator) == "webauthn_challenge"
    assert check(dict(first, signature=as_single), authenticator) == "webauthn_challenge"


@pytest.mark.parametrize("batch", [None, "sha256:" + "1" * 64, [1, 2], []])
def test_malformed_batch_list_is_malformed(authenticator: Any, batch: Any) -> None:
    # Step 3 rejects these first; called directly, the check does not guess a challenge.
    event = batch_signed(authenticator, three_events())[0]
    event["signature"]["batch"] = batch
    assert check(event, authenticator) == "webauthn_malformed"


def test_batch_assertion_flags_are_checked(authenticator: Any) -> None:
    event = batch_signed(authenticator, three_events(), flags=soft.FLAG_UP)[0]
    assert check(event, authenticator) == "webauthn_user_verified"


def test_rp_id_is_origin_host() -> None:
    assert rp_id_for_origin("http://localhost:7340") == "localhost"
    assert rp_id_for_origin("https://App.Example.com") == "app.example.com"
    assert rp_id_for_origin("not an origin") is None


def test_ed25519_roundtrip_and_tamper() -> None:
    sk = Ed25519PrivateKey.from_private_bytes(hashlib.sha256(b"k").digest())
    event = sign_ed25519(person_event(), sk, "k_node")
    pk = ed25519_public_key(sk.public_key().public_bytes_raw())
    assert verify_ed25519(event, pk)
    event["signature"]["value"] = event["signature"]["value"][:-2] + "AA"
    assert not verify_ed25519(event, pk)


def test_public_key_parsing() -> None:
    with pytest.raises(ValueError):
        public_key_for("node", b"\x00" * 31)
    with pytest.raises(ValueError):
        public_key_for("presence", b"\x02" + b"\x00" * 32)
    with pytest.raises(ValueError):
        public_key_for("quantum", b"")


@pytest.mark.parametrize("text", ["a", "ab=", "a+b/", "AB"])
def test_strict_base64url(text: str) -> None:
    # "AB" decodes but its unused bits are not zero, so it is not canonical.
    with pytest.raises(ValueError):
        b64url_decode(text)
