"""Every existing vector in spec/vectors passes through agatha_core, not only the reference."""

import json
from pathlib import Path
from typing import Any

import pytest
import rfc8785
from agatha_core.canonical import FormatError, canonical_bytes
from agatha_core.clock import next_clock
from agatha_core.crypto import ed25519_public_key, sign_ed25519, verify_ed25519
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.ids import (
    batch_challenge,
    batch_message,
    body,
    compute_id,
    event_path,
    signed_message,
)
from agatha_core.validate import KeyInfo, check_structure
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

VECTORS = Path(__file__).resolve().parents[2] / "spec" / "vectors"


def load(name: str) -> Any:
    return json.loads((VECTORS / name).read_text(encoding="utf-8"))


CANON = load("canonicalization.json")


@pytest.mark.parametrize("case", CANON["valid"], ids=lambda c: c["name"])
def test_canonical_valid(case: dict[str, Any]) -> None:
    out = canonical_bytes(case["input"])
    assert out.hex() == case["canonical_hex"]
    assert out.decode("utf-8") == case["canonical"]
    assert rfc8785.dumps(case["input"]) == out


@pytest.mark.parametrize("case", CANON["invalid"], ids=lambda c: c["name"])
def test_canonical_invalid(case: dict[str, Any]) -> None:
    with pytest.raises(FormatError) as exc:
        canonical_bytes(case["input"])
    assert str(exc.value) == case["error"]


def test_ed25519_vector() -> None:
    v = load("ed25519.json")
    sk = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(v["seed_hex"]))
    signed = sign_ed25519(v["event_without_id"], sk, v["key_id"])
    assert canonical_bytes(body(signed)).decode("utf-8") == v["canonical_body"]
    assert signed["id"] == v["id"] == compute_id(v["signed_event"])
    assert signed_message(signed["id"]).decode("utf-8") == v["message"]
    assert signed["signature"]["value"] == v["signature_b64url"]
    assert signed == v["signed_event"]
    pk = ed25519_public_key(bytes.fromhex(v["public_key_hex"]))
    assert verify_ed25519(v["signed_event"], pk)
    tampered = dict(v["signed_event"], id="sha256:" + "0" * 64)
    assert not verify_ed25519(tampered, pk)


@pytest.mark.parametrize("case", load("clock.json")["cases"])
def test_clock(case: dict[str, Any]) -> None:
    got = next_clock(case["wall_ms"], case["parents"], "n")
    assert {"ms": got["ms"], "c": got["c"]} == case["expected"]
    assert got["node"] == "n"


@pytest.mark.parametrize("case", load("paths.json")["cases"])
def test_paths(case: dict[str, Any]) -> None:
    assert event_path(case["id"]) == case["path"]


WEBAUTHN = load("webauthn.json")


@pytest.mark.parametrize("case", WEBAUTHN["cases"], ids=lambda c: c["name"])
def test_webauthn_vectors(case: dict[str, Any]) -> None:
    keys = {
        key_id: [KeyInfo(v["key_class"], b64url_decode(v["public_key"]))]
        for key_id, v in WEBAUTHN["keys"].items()
    }
    verdict = check_structure(
        case["event"], {}, keys, WEBAUTHN["origins"], WEBAUTHN.get("rp_ids", [])
    )
    assert verdict.status == case["expected_status"]
    assert verdict.code == case["expected_code"]


def test_webauthn_vectors_cover_missing_uv() -> None:
    assert any(c["expected_code"] == "webauthn_user_verified" for c in WEBAUTHN["cases"])


WEBAUTHN_BATCH = load("webauthn_batch.json")


@pytest.mark.parametrize("case", WEBAUTHN_BATCH["cases"], ids=lambda c: c["name"])
def test_webauthn_batch_vectors(case: dict[str, Any]) -> None:
    # Each event alone: the case's known events (none for most), the keys and the team
    # origins.
    keys = {
        key_id: [KeyInfo(v["key_class"], b64url_decode(v["public_key"]))]
        for key_id, v in WEBAUTHN_BATCH["keys"].items()
    }
    known = {e["id"]: e for e in case.get("known", [])}
    verdict = check_structure(case["event"], known, keys, WEBAUTHN_BATCH["origins"])
    assert verdict.status == case["expected_status"]
    assert verdict.code == case["expected_code"]


def test_webauthn_batch_message_and_challenge() -> None:
    batch = WEBAUTHN_BATCH["batch"]
    assert batch_message(batch).decode("utf-8") == WEBAUTHN_BATCH["batch_message"]
    assert b64url_encode(batch_challenge(batch)) == WEBAUTHN_BATCH["challenge_b64url"]


def test_webauthn_batch_vectors_cover_every_check() -> None:
    codes = {c["expected_code"] for c in WEBAUTHN_BATCH["cases"]}
    assert codes == {
        "",
        "envelope_invalid",
        "webauthn_challenge",
        "webauthn_user_verified",
        "key_class_mismatch",
        "scheme_not_allowed",
        "batch_shape",
    }
