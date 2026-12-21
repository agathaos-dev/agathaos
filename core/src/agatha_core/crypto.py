"""Signatures: ed25519 for nodes, agents and systems; webauthn-es256 for persons (spec section 3).

A person may also sign several events with one assertion, `webauthn-es256-batch`:
the challenge is SHA-256 of the batch message M_B, every other check is the same.

WebAuthn assertion checks follow W3C Web Authentication Level 3 (Recommendation,
2026-08-25), section 7.2, restricted to what an event carries: clientDataJSON,
authenticatorData and the signature. The relying party ID is the host of the
matched origin (docs/spec-questions/0002-webauthn-rp-id.md) or one of the team's
RP IDs, which its other origins reach through Related Origin Requests (WebAuthn
L3, section 5.11; SPEC section 3; docs/decisions/0159).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey

from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.ids import (
    batch_challenge,
    batch_problem,
    body,
    compute_id,
    signed_message,
    webauthn_challenge,
)

ED25519 = "ed25519"
WEBAUTHN_ES256 = "webauthn-es256"
WEBAUTHN_ES256_BATCH = "webauthn-es256-batch"
WEBAUTHN_SCHEMES = (WEBAUTHN_ES256, WEBAUTHN_ES256_BATCH)

# Authenticator data flags (WebAuthn L3, section 6.1).
FLAG_UP = 0x01
FLAG_UV = 0x04
FLAG_BE = 0x08
FLAG_BS = 0x10
AUTH_DATA_MIN_LENGTH = 37


# --------------------------------------------------------------------------
# Keys
# --------------------------------------------------------------------------


def ed25519_public_key(raw: bytes) -> Ed25519PublicKey:
    """Raw 32-byte ed25519 public key. Raises ValueError."""
    if len(raw) != 32:
        raise ValueError("ed25519 public key must be 32 bytes")
    return Ed25519PublicKey.from_public_bytes(raw)


def p256_public_key(raw: bytes) -> ec.EllipticCurvePublicKey:
    """Uncompressed SEC1 P-256 point (65 bytes, 0x04 || X || Y). Raises ValueError."""
    if len(raw) != 65 or raw[0] != 0x04:
        raise ValueError("P-256 public key must be a 65-byte uncompressed point")
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)


def x25519_public_key(raw: bytes) -> X25519PublicKey:
    """Raw 32-byte X25519 public key of an `encryption` key. Raises ValueError."""
    if len(raw) != 32:
        raise ValueError("X25519 public key must be 32 bytes")
    return X25519PublicKey.from_public_bytes(raw)


def public_key_for(
    key_class: str, raw: bytes
) -> Ed25519PublicKey | ec.EllipticCurvePublicKey | X25519PublicKey:
    """Public key object for a registered key: presence keys are P-256, node keys ed25519,
    encryption keys X25519 (they wrap scope keys and never sign)."""
    if key_class == "presence":
        return p256_public_key(raw)
    if key_class == "node":
        return ed25519_public_key(raw)
    if key_class == "encryption":
        return x25519_public_key(raw)
    raise ValueError(f"unknown key class {key_class}")


# --------------------------------------------------------------------------
# ed25519
# --------------------------------------------------------------------------


def sign_ed25519(
    event: Mapping[str, Any], private_key: Ed25519PrivateKey, key_id: str
) -> dict[str, Any]:
    """Return a copy of the event with id and ed25519 signature set."""
    out = body(event)
    out["id"] = compute_id(out)
    sig = private_key.sign(signed_message(out["id"]))
    out["signature"] = {"scheme": ED25519, "key": key_id, "value": b64url_encode(sig)}
    return out


def verify_ed25519(event: Mapping[str, Any], public_key: Ed25519PublicKey) -> bool:
    """True if the signature value signs M for the event's id."""
    try:
        signature = event["signature"]["value"]
        public_key.verify(b64url_decode(signature), signed_message(event["id"]))
    except (InvalidSignature, KeyError, TypeError, ValueError):
        return False
    return True


# --------------------------------------------------------------------------
# webauthn-es256
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class WebAuthnFailure:
    """Why a webauthn-es256 signature was rejected: stable code and a message."""

    code: str
    message: str


def _fail(code: str, message: str) -> WebAuthnFailure:
    return WebAuthnFailure(code, "webauthn: " + message)


def rp_id_for_origin(origin: str) -> str | None:
    """RP ID used for an origin: its host, lowercase, without port."""
    try:
        host = urlsplit(origin).hostname
    except ValueError:
        return None
    return host or None


def assertion_rp_id(rp_id_hash: bytes, origin: str, rp_ids: Collection[str]) -> str | None:
    """The RP ID an assertion's rpIdHash names: the host of its origin, else one of
    the team's RP IDs; None when it is neither (spec section 3)."""
    host = rp_id_for_origin(origin)
    for rp_id in ([host] if host is not None else []) + sorted(rp_ids):
        if rp_id_hash == hashlib.sha256(rp_id.encode("utf-8")).digest():
            return rp_id
    return None


def assertion_rp_id_hash(signature: Mapping[str, Any]) -> bytes | None:
    """The rpIdHash of a WebAuthn assertion: the first 32 bytes of its authenticatorData."""
    try:
        auth_data = b64url_decode(signature["authenticator"])
    except (KeyError, TypeError, ValueError):
        return None
    return auth_data[:32] if len(auth_data) >= 32 else None


def assertion_origin(signature: Mapping[str, Any]) -> str | None:
    """The origin a WebAuthn assertion was made at, read from its clientDataJSON."""
    try:
        client = json.loads(b64url_decode(signature["client"]).decode("utf-8"))
    except (KeyError, TypeError, ValueError, UnicodeDecodeError):
        return None
    origin = client.get("origin") if isinstance(client, dict) else None
    return origin if isinstance(origin, str) else None


def verify_webauthn_es256(
    event: Mapping[str, Any],
    public_key: ec.EllipticCurvePublicKey,
    origins: Collection[str],
    rp_ids: Collection[str] = (),
) -> WebAuthnFailure | None:
    """Check a person event's assertion, single or batch. Returns None when valid.

    `origins` are the team's `webauthn_origins`, `rp_ids` its declared RP IDs
    (`team.rp_id_added`), both as seen from the event's history. The event id is trusted to match
    its canonical body (checked before this, spec section 8 step 2), and the batch
    of a batch signature to be well formed (step 3); a malformed one is rejected.
    """
    signature = event.get("signature")
    if not isinstance(signature, Mapping):
        return _fail("webauthn_malformed", "signature is not an object")
    event_id = str(event.get("id"))
    if signature.get("scheme") == WEBAUTHN_ES256_BATCH:
        batch = signature.get("batch")
        if not isinstance(batch, list) or batch_problem(batch, event_id) is not None:
            return _fail("webauthn_malformed", "batch is not a batch holding the event")
        challenge = batch_challenge(batch)
    else:
        challenge = webauthn_challenge(event_id)
    try:
        auth_data = b64url_decode(signature["authenticator"])
        client_data = b64url_decode(signature["client"])
        sig = b64url_decode(signature["value"])
    except (KeyError, ValueError):
        return _fail("webauthn_malformed", "authenticator, client and value must be base64url")
    if len(auth_data) < AUTH_DATA_MIN_LENGTH:
        return _fail("webauthn_malformed", "authenticator data is too short")
    try:
        client = json.loads(client_data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _fail("webauthn_malformed", "client data is not JSON")
    if not isinstance(client, dict):
        return _fail("webauthn_malformed", "client data is not an object")

    # W3C WebAuthn L3, section 7.2, in its order.
    if client.get("type") != "webauthn.get":
        return _fail("webauthn_type", "client data type is not webauthn.get")
    if client.get("challenge") != b64url_encode(challenge):
        return _fail("webauthn_challenge", "challenge is not SHA-256 of the signed message")
    origin = client.get("origin")
    if not isinstance(origin, str) or origin not in origins:
        return _fail("webauthn_origin", "origin is not one of the team's webauthn_origins")
    if client.get("crossOrigin") is True or "topOrigin" in client:
        return _fail("webauthn_cross_origin", "cross-origin assertions are not accepted")
    if assertion_rp_id(auth_data[:32], origin, rp_ids) is None:
        return _fail("webauthn_rp_id", "rpIdHash is neither the origin's host nor a team RP ID")
    flags = auth_data[32]
    if not flags & FLAG_UP:
        return _fail("webauthn_user_present", "user presence flag (UP) not set")
    if not flags & FLAG_UV:
        return _fail("webauthn_user_verified", "user verification flag (UV) not set")
    if flags & FLAG_BS and not flags & FLAG_BE:
        return _fail("webauthn_backup_state", "backup state set without backup eligibility")
    signed = auth_data + hashlib.sha256(client_data).digest()
    try:
        public_key.verify(sig, signed, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        return WebAuthnFailure("bad_signature", "bad signature")
    return None
