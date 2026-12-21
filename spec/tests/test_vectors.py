"""Verify spec/vectors against the reference implementation.

Canonicalization is also checked against an independent RFC 8785
implementation (the `rfc8785` package), so the reference is not only
checking itself.
"""

import hashlib
import json
import sys
from pathlib import Path

import pytest
import rfc8785
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hpke
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reference"))
import agatha_ref as ref  # noqa: E402


def load(name):
    return json.loads((ROOT / "vectors" / name).read_text(encoding="utf-8"))


CANON = load("canonicalization.json")


@pytest.mark.parametrize("case", CANON["valid"], ids=lambda c: c["name"])
def test_canonical_matches_vector(case):
    assert ref.canonical_bytes(case["input"]).hex() == case["canonical_hex"]


@pytest.mark.parametrize("case", CANON["valid"], ids=lambda c: c["name"])
def test_canonical_matches_independent_rfc8785(case):
    assert rfc8785.dumps(case["input"]).hex() == case["canonical_hex"]


@pytest.mark.parametrize("case", CANON["invalid"], ids=lambda c: c["name"])
def test_invalid_values_rejected(case):
    with pytest.raises(ref.FormatError):
        ref.canonical_bytes(case["input"])


def test_ed25519_vector():
    v = load("ed25519.json")
    sk = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(v["seed_hex"]))
    signed = ref.sign_ed25519(v["event_without_id"], sk, v["key_id"])
    assert ref.canonical_bytes(ref.body(signed)).decode() == v["canonical_body"]
    assert signed["id"] == v["id"]
    assert ref.signed_message(signed["id"]).decode() == v["message"]
    assert signed["signature"]["value"] == v["signature_b64url"]
    pk = Ed25519PublicKey.from_public_bytes(bytes.fromhex(v["public_key_hex"]))
    assert ref.verify_ed25519(v["signed_event"], pk)


STRUCT = load("structural.json")
KEYS = {
    k: {"key_class": v["key_class"],
        "public_key": (Ed25519PublicKey.from_public_bytes(bytes.fromhex(v["public_key_hex"]))
                       if v["key_class"] == "node" else bytes.fromhex(v["public_key_hex"]))}
    for k, v in STRUCT["keys"].items()
}
BY_ID = {e["id"]: e for e in STRUCT["events"]}


def test_chain_events_are_valid_in_order():
    known = {}
    for event_id in load("ordering.json")["expected_order"]:
        verdict = ref.check_structure(BY_ID[event_id], known, KEYS)
        assert verdict.status == "valid", (event_id, verdict)
        known[event_id] = BY_ID[event_id]


@pytest.mark.parametrize("sc", STRUCT["scenarios"], ids=lambda s: s["name"])
def test_structural_scenarios(sc):
    known = {i: BY_ID[i] for i in sc["known"]}
    verdict = ref.check_structure(sc["event"], known, KEYS)
    assert verdict.status == sc["expected_status"]
    assert verdict.reason == sc["expected_reason"]


WEBAUTHN_BATCH = load("webauthn_batch.json")
# Codes the reference decides: it checks `batch` and the scheme, not assertions (core does).
REFERENCE_CODES = {"envelope_invalid", "scheme_not_allowed", "key_class_mismatch", "batch_shape"}


def test_batch_message_vector():
    v = WEBAUTHN_BATCH
    message = ref.batch_message(v["batch"])
    assert message.decode() == v["batch_message"]
    assert ref.b64url(hashlib.sha256(message).digest()) == v["challenge_b64url"]


@pytest.mark.parametrize("case", WEBAUTHN_BATCH["cases"], ids=lambda c: c["name"])
def test_batch_list_and_scheme(case):
    keys = {
        k: {"key_class": v["key_class"],
            "public_key": (Ed25519PublicKey.from_public_bytes(bytes.fromhex(v["public_key_hex"]))
                           if v["key_class"] == "node" else bytes.fromhex(v["public_key_hex"]))}
        for k, v in WEBAUTHN_BATCH["keys"].items()
    }
    known = {e["id"]: e for e in case.get("known", [])}
    verdict = ref.check_structure(case["event"], known, keys)
    expected = "invalid" if case["expected_code"] in REFERENCE_CODES else "valid"
    assert verdict.status == expected, verdict


def test_ordering_is_independent_of_input_order():
    v = load("ordering.json")
    by_id = {e["id"]: e for e in v["events"]}
    for input_order in v["input_orders"]:
        assert ref.order([by_id[i] for i in input_order]) == v["expected_order"]


@pytest.mark.parametrize("case", load("clock.json")["cases"])
def test_clock(case):
    got = ref.next_clock(case["wall_ms"], case["parents"], "n")
    assert {"ms": got["ms"], "c": got["c"]} == case["expected"]


@pytest.mark.parametrize("case", load("paths.json")["cases"])
def test_paths(case):
    assert ref.event_path(case["id"]) == case["path"]


CONTENT = load("content.json")
SCOPE_KEY = bytes.fromhex(CONTENT["scope_key_hex"])


def test_content_blob():
    v, b = CONTENT, CONTENT["blob"]
    blob, fields = ref.encrypt_content(SCOPE_KEY, v["team"], v["key_scope"], b["plaintext"],
                                       bytes.fromhex(b["nonce_hex"]))
    assert blob.hex() == b["blob_hex"]
    assert fields == b["content"]
    assert ref.canonical_bytes(b["plaintext"]).decode() == b["plaintext_canonical"]
    assert ref.content_aad(v["team"], v["key_scope"]).decode() == b["aad"]
    assert ref.decrypt_content(SCOPE_KEY, v["team"], fields, blob) == b["plaintext"]
    assert ref.blob_path(v["key_scope"], fields["hash"]) == b["path"]


@pytest.mark.parametrize("case", CONTENT["blob_invalid"], ids=lambda c: c["name"])
def test_content_blob_invalid(case):
    error = InvalidTag if case["error"] == "tag" else ValueError
    with pytest.raises(error):
        ref.decrypt_content(SCOPE_KEY, CONTENT["team"], case["content"],
                            bytes.fromhex(case["blob_hex"]))


def test_wrapped_scope_key():
    v, w = CONTENT, CONTENT["wrap"]
    recipient = X25519PrivateKey.from_private_bytes(bytes.fromhex(w["recipient_private_hex"]))
    public = recipient.public_key().public_bytes_raw()
    assert public.hex() == w["recipient_public_hex"]
    info = ref.wrap_info(v["team"], v["scope"], v["key_scope"], w["recipient"])
    assert info.decode() == w["info"]
    ephemeral = X25519PrivateKey.from_private_bytes(bytes.fromhex(w["ephemeral_private_hex"]))
    assert ref.b64url(ref.hpke_seal(public, info, SCOPE_KEY, ephemeral)) == w["wrapped_b64url"]
    wrapped = ref.b64url_decode(w["wrapped_b64url"])
    assert ref.hpke_open(recipient, info, wrapped) == SCOPE_KEY
    # An independent HPKE implementation opens it too.
    suite = hpke.Suite(hpke.KEM.X25519, hpke.KDF.HKDF_SHA256, hpke.AEAD.AES_256_GCM)
    assert suite.decrypt(wrapped, recipient, info) == SCOPE_KEY


def test_wrap_record():
    w = CONTENT["wrap"]
    record = w["record"]
    assert record["wrapped"] == w["wrapped_b64url"]
    assert ref.wrap_message(record).decode() == w["message"]
    signer = Ed25519PublicKey.from_public_bytes(bytes.fromhex(w["signer"]["public_key_hex"]))
    assert record["signature"]["key"] == w["signer"]["key"]
    assert ref.verify_wrap_record(record, signer)
    assert ref.wrap_path(record["key_scope"], record["recipient"]) == w["path"]


@pytest.mark.parametrize("case", CONTENT["wrap_invalid"], ids=lambda c: c["name"])
def test_wrap_record_invalid(case):
    w = CONTENT["wrap"]
    signer = Ed25519PublicKey.from_public_bytes(bytes.fromhex(w["signer"]["public_key_hex"]))
    assert not ref.verify_wrap_record(case["record"], signer)
    recipient = X25519PrivateKey.from_private_bytes(bytes.fromhex(w["recipient_private_hex"]))
    with pytest.raises(InvalidTag):
        ref.hpke_open(recipient, case["info"].encode(), ref.b64url_decode(case["record"]["wrapped"]))
