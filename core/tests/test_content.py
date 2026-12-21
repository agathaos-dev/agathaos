"""Separable content (spec sections 3 and 10): blobs, wrapped scope keys, wrap records."""

from typing import Any

import pytest
from agatha_core import content
from agatha_core.canonical import canonical_bytes, parse_json
from agatha_core.crypto import sign_ed25519
from agatha_core.encoding import b64url_decode, b64url_encode
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from testkit import load_reference, load_vector

V = load_vector("content.json")
SCOPE_KEY = bytes.fromhex(V["scope_key_hex"])
WRAP = V["wrap"]
RECIPIENT = X25519PrivateKey.from_private_bytes(bytes.fromhex(WRAP["recipient_private_hex"]))
SIGNER = Ed25519PublicKey.from_public_bytes(bytes.fromhex(WRAP["signer"]["public_key_hex"]))
ref = load_reference("agatha_ref")


# -- vectors -----------------------------------------------------------------------


def test_blob_vector() -> None:
    b = V["blob"]
    blob, fields = content.encrypt(
        SCOPE_KEY, V["team"], V["key_scope"], b["plaintext"], bytes.fromhex(b["nonce_hex"])
    )
    assert blob.hex() == b["blob_hex"]
    assert fields == b["content"]
    assert content.content_aad(V["team"], V["key_scope"]).decode() == b["aad"]
    assert content.decrypt(SCOPE_KEY, V["team"], fields, blob) == b["plaintext"]
    assert content.blob_path(V["key_scope"], fields["hash"]) == b["path"]


CODES = {"hash": "hash_mismatch", "tag": "invalid_tag", "cipher": "unknown_cipher"}


@pytest.mark.parametrize("case", V["blob_invalid"], ids=lambda c: c["name"])
def test_blob_vector_invalid(case: dict[str, Any]) -> None:
    with pytest.raises(content.ContentError) as exc:
        content.decrypt(SCOPE_KEY, V["team"], case["content"], bytes.fromhex(case["blob_hex"]))
    assert exc.value.code == CODES[case["error"]]


def test_wrap_vector() -> None:
    info = content.wrap_info(V["team"], V["scope"], V["key_scope"], WRAP["recipient"])
    assert info.decode() == WRAP["info"]
    record = WRAP["record"]
    assert content.wrap_message(record).decode() == WRAP["message"]
    assert content.verify_wrap_record(record, SIGNER)
    assert content.open_wrap_record(record, RECIPIENT) == SCOPE_KEY
    assert content.wrap_path(V["key_scope"], WRAP["recipient"]) == WRAP["path"]


@pytest.mark.parametrize("case", V["wrap_invalid"], ids=lambda c: c["name"])
def test_wrap_vector_invalid(case: dict[str, Any]) -> None:
    assert not content.verify_wrap_record(case["record"], SIGNER)
    with pytest.raises(content.ContentError) as exc:
        content.open_wrap_record(case["record"], RECIPIENT)
    assert exc.value.code == "invalid_wrap"


# -- round trips and bindings ---------------------------------------------------------


def test_encrypt_round_trip_with_fresh_key_and_nonce() -> None:
    key, key_scope = content.new_scope_key(), content.new_key_scope()
    assert content.is_key_scope(key_scope)
    plaintext = {"kind": "session.summary", "text": "ñandú 漢字"}
    first, fields = content.encrypt(key, "tm_test", key_scope, plaintext)
    second, _ = content.encrypt(key, "tm_test", key_scope, plaintext)
    assert first != second  # random nonces
    assert fields["cipher"] == content.CIPHER and fields["key_scope"] == key_scope
    assert content.decrypt(key, "tm_test", fields, first) == plaintext
    with pytest.raises(content.ContentError) as exc:
        content.decrypt(key, "tm_other", fields, first)
    assert exc.value.code == "invalid_tag"


def test_plaintext_size_limit() -> None:
    text = "x" * content.MAX_PLAINTEXT
    with pytest.raises(content.ContentError) as exc:
        content.encrypt(content.new_scope_key(), "tm_test", content.new_key_scope(), {"text": text})
    assert exc.value.code == "too_large"


def test_new_wrap_record_opens_only_for_its_recipient() -> None:
    signer = Ed25519PrivateKey.generate()
    other = X25519PrivateKey.generate()
    key_scope = content.new_key_scope()
    record = content.make_wrap_record(
        "tm_test",
        "sha256:" + "1" * 64,
        key_scope,
        "k_ana_mac_x25519",
        RECIPIENT.public_key().public_bytes_raw(),
        SCOPE_KEY,
        signer,
        "k_luis_mac",
    )
    assert record["signature"]["key"] == "k_luis_mac"
    assert content.verify_wrap_record(record, signer.public_key())
    assert content.open_wrap_record(record, RECIPIENT) == SCOPE_KEY
    with pytest.raises(content.ContentError):
        content.open_wrap_record(record, other)
    # The reference opens it too: the wire format is the spec's.
    info = ref.wrap_info("tm_test", record["scope"], key_scope, "k_ana_mac_x25519")
    assert ref.hpke_open(RECIPIENT, info, b64url_decode(record["wrapped"])) == SCOPE_KEY
    # Bound to team, scope, key scope and recipient.
    for field, value in (("team", "tm_x"), ("scope", "team"), ("key_scope", "ks_" + "0" * 32)):
        moved = dict(record, **{field: value})
        with pytest.raises(content.ContentError):
            content.open_wrap_record(moved, RECIPIENT)


def test_record_file_round_trip() -> None:
    raw = content.record_file_bytes(WRAP["record"])
    assert raw == canonical_bytes(WRAP["record"]) + b"\n"
    assert parse_json(raw) == WRAP["record"]


def test_an_event_signature_is_not_a_wrap_signature() -> None:
    """Domain separation: the same key signs both, the messages never coincide."""
    signer = Ed25519PrivateKey.generate()
    record = {k: v for k, v in WRAP["record"].items() if k != "signature"}
    as_event = sign_ed25519(record, signer, "k_luis_mac")
    forged = dict(record, signature=as_event["signature"])
    assert not content.verify_wrap_record(forged, signer.public_key())


def test_paths_refuse_unsafe_names() -> None:
    with pytest.raises(ValueError):
        content.wrap_path(V["key_scope"], "../escape")
    with pytest.raises(ValueError):
        content.blob_path("ks_short", V["blob"]["content"]["hash"])
    with pytest.raises(ValueError):
        content.blob_path(V["key_scope"], "sha256:xyz")


def test_x25519_private_key_encoding() -> None:
    key = X25519PrivateKey.generate()
    text = content.encode_private_key(key)
    assert content.decode_private_key(text).public_key().public_bytes_raw() == (
        key.public_key().public_bytes_raw()
    )
    assert content.public_key_b64url(key) == b64url_encode(key.public_key().public_bytes_raw())
