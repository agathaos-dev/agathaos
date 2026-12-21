"""The node's half of the passkey ceremonies (docs/specs/04-decisions-inbox.md).

W3C Web Authentication Level 3 (Recommendation, 2026-08-25). The node builds
the options for `navigator.credentials.create` (ES256 only, discoverable
credential and user verification required, no attestation) and for
`navigator.credentials.get` (challenge = SHA-256(M) of the draft's id, or
SHA-256(M_B) of a batch of drafts, user verification required), and checks a
registration response before it binds a credential id to a P-256 key in the
node config.

The RP ID of a ceremony is the origin's host, or the team's RP ID (SPEC section
3, "One RP ID"; decision fe6874c9) at an origin browsers let use it through
Related Origin Requests: one with a registrable domain, never localhost or an
IP address (W3C WebAuthn L3, section 5.11.1; recorded in
spec/reference/fixtures/ror-chromium.json).

Assertions on person events are not checked here: core verifies them when the
signed event is stored (`agatha_core.crypto.verify_webauthn_es256`, CLAUDE.md
invariant 1). The one assertion checked here is a login on a hosted node
(`verify_login`, docs/decisions/0139): it signs a random challenge, not an
event, and opens a session; it never reaches the log. Attestation is `none`,
so a registration proves nothing about the authenticator; human authority
comes from the UP and UV flags core requires on every signature.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
from collections.abc import Sequence
from typing import Any

from agatha_core.crypto import (
    FLAG_BE,
    FLAG_BS,
    FLAG_UP,
    FLAG_UV,
    assertion_rp_id,
    rp_id_for_origin,
)
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.ids import webauthn_challenge
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

RP_NAME = "Agatha"
ES256 = -7
TIMEOUT_MS = 120_000
FLAG_AT = 0x40
# COSE_Key labels and values of an ES256 credential (RFC 9052, RFC 9053).
COSE_KTY, COSE_ALG, COSE_CRV, COSE_X, COSE_Y = 1, 3, -1, -2, -3
COSE_EC2, COSE_P256 = 2, 1


class RegistrationError(ValueError):
    """A registration response the node does not accept."""


class LoginError(ValueError):
    """A login assertion the node does not accept."""


def rp_id(origin: str) -> str:
    """The RP ID of an origin: its host (docs/spec-questions/0002)."""
    host = rp_id_for_origin(origin)
    if host is None:
        raise RegistrationError(f"origin {origin!r} has no host")
    return host


def related(origin: str) -> bool:
    """Whether browsers let `origin` use an RP ID of another host: it needs a
    registrable domain, which localhost and IP addresses lack (WebAuthn L3, 5.11.1)."""
    host = rp_id_for_origin(origin)
    if host is None or "." not in host or host.endswith(".localhost"):
        return False
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return True
    return False


def ceremony_rp_id(origin: str, rp_ids: Sequence[str] = ()) -> str:
    """The RP ID of a ceremony at `origin`: the team's latest RP ID when the origin
    may use it, else the origin's host."""
    if rp_ids and related(origin):
        return rp_ids[-1]
    return rp_id(origin)


def creation_options(
    origin: str,
    challenge: bytes,
    user_id: bytes,
    person: str,
    display_name: str,
    exclude: list[str] | None = None,
    attachment: str | None = None,
    rp_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """PublicKeyCredentialCreationOptions, byte fields as base64url (the page decodes them).

    `exclude` lists the person's passkeys in the team, so an authenticator that
    holds one makes no second one (section 5.4, `excludeCredentials`).
    `attachment` `cross-platform` (`authenticatorSelection.authenticatorAttachment`)
    keeps the passkey of a person who is not this node's off this computer's own
    authenticators, such as its keychain: a security key or a phone instead.
    """
    selection: dict[str, Any] = {
        "residentKey": "required",
        "requireResidentKey": True,
        "userVerification": "required",
    }
    if attachment is not None:
        selection["authenticatorAttachment"] = attachment
    return {
        "rp": {"id": ceremony_rp_id(origin, rp_ids), "name": RP_NAME},
        "user": {"id": b64url_encode(user_id), "name": person, "displayName": display_name},
        "challenge": b64url_encode(challenge),
        "pubKeyCredParams": [{"type": "public-key", "alg": ES256}],
        "excludeCredentials": [{"type": "public-key", "id": c} for c in exclude or []],
        "authenticatorSelection": selection,
        "attestation": "none",
        "timeout": TIMEOUT_MS,
    }


def request_options(
    origin: str, event_id: str, credential_ids: list[str], rp_ids: Sequence[str] = ()
) -> dict[str, Any]:
    """PublicKeyCredentialRequestOptions for signing the person event `event_id`."""
    return challenge_options(origin, webauthn_challenge(event_id), credential_ids, rp_ids)


def challenge_options(
    origin: str, challenge: bytes, credential_ids: list[str], rp_ids: Sequence[str] = ()
) -> dict[str, Any]:
    """PublicKeyCredentialRequestOptions for a given challenge: SHA-256(M) of one
    event, or SHA-256(M_B) of a batch (`agatha_core.ids.batch_challenge`)."""
    return {
        "challenge": b64url_encode(challenge),
        "rpId": ceremony_rp_id(origin, rp_ids),
        "allowCredentials": [{"type": "public-key", "id": c} for c in credential_ids],
        "userVerification": "required",
        "timeout": TIMEOUT_MS,
    }


def public_key_from_spki(spki: bytes) -> bytes:
    """The 65-byte uncompressed P-256 point of a DER SubjectPublicKeyInfo.

    `getPublicKey()` returns the SPKI (WebAuthn L3, section 5.2.1.1); for ES256
    its last 65 bytes are the point, which the key loader confirms.
    """
    try:
        key = serialization.load_der_public_key(spki)
    except ValueError as exc:
        raise RegistrationError("public key is not a DER SubjectPublicKeyInfo") from exc
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise RegistrationError("public key is not a P-256 key (ES256)")
    point = key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    if spki[-65:] != point:
        raise RegistrationError("public key is not an uncompressed P-256 point")
    return point


def _cbor_head(data: bytes, pos: int) -> tuple[int, int, int]:
    """Major type, argument and next position of a CBOR item head (RFC 8949, section 3)."""
    if pos >= len(data):
        raise RegistrationError("COSE key is truncated")
    major, info = data[pos] >> 5, data[pos] & 0x1F
    if info < 24:
        return major, info, pos + 1
    size = {24: 1, 25: 2, 26: 4, 27: 8}.get(info)
    if size is None or pos + 1 + size > len(data):
        raise RegistrationError("COSE key is not definite-length CBOR")
    return major, int.from_bytes(data[pos + 1 : pos + 1 + size], "big"), pos + 1 + size


def _cbor_scalar(data: bytes, pos: int) -> tuple[int | bytes, int]:
    """An integer or a byte string, the only values of an EC2 COSE key."""
    major, arg, pos = _cbor_head(data, pos)
    if major == 0:
        return arg, pos
    if major == 1:
        return -1 - arg, pos
    if major == 2 and pos + arg <= len(data):
        return data[pos : pos + arg], pos + arg
    raise RegistrationError("COSE key holds a value other than an integer or bytes")


def cose_key(data: bytes) -> dict[int, int | bytes]:
    """The COSE_Key map at the start of `data` (credentialPublicKey, section 6.5.1)."""
    major, count, pos = _cbor_head(data, 0)
    if major != 5:
        raise RegistrationError("COSE key is not a CBOR map")
    out: dict[int, int | bytes] = {}
    for _ in range(count):
        label, pos = _cbor_scalar(data, pos)
        value, pos = _cbor_scalar(data, pos)
        if not isinstance(label, int):
            raise RegistrationError("COSE key label is not an integer")
        out[label] = value
    return out


def _decode(name: str, value: Any) -> bytes:
    try:
        return b64url_decode(value)
    except (TypeError, ValueError) as exc:
        raise RegistrationError(f"{name} is not base64url") from exc


def verify_registration(
    *,
    origins: list[str],
    challenge: bytes,
    credential_id: str,
    client: str,
    authenticator: str,
    public_key: str,
    rp_ids: Sequence[str] = (),
) -> tuple[str, bytes]:
    """Check a registration response (WebAuthn L3, section 7.1, without attestation).
    Its rpIdHash names the origin's host or one of the team's RP IDs (`rp_ids`).

    Returns the origin used and the 65-byte P-256 point. Raises RegistrationError.
    """
    client_data = _decode("client", client)
    auth_data = _decode("authenticator", authenticator)
    cred = _decode("credential_id", credential_id)
    point = public_key_from_spki(_decode("public_key", public_key))
    try:
        c = json.loads(client_data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistrationError("client data is not JSON") from exc
    if not isinstance(c, dict) or c.get("type") != "webauthn.create":
        raise RegistrationError("client data type is not webauthn.create")
    if c.get("challenge") != b64url_encode(challenge):
        raise RegistrationError("challenge is not the one issued for this registration")
    origin = c.get("origin")
    if not isinstance(origin, str) or origin not in origins:
        raise RegistrationError("origin is not one of the team's webauthn_origins")
    if c.get("crossOrigin") is True or "topOrigin" in c:
        raise RegistrationError("cross-origin registrations are not accepted")
    if len(auth_data) < 55 or assertion_rp_id(auth_data[:32], origin, rp_ids) is None:
        raise RegistrationError("rpIdHash is neither the origin's host nor a team RP ID")
    flags = auth_data[32]
    if not flags & FLAG_UP or not flags & FLAG_UV:
        raise RegistrationError("user presence and verification (UP, UV) are required")
    if flags & FLAG_BS and not flags & FLAG_BE:
        raise RegistrationError("backup state set without backup eligibility")
    if not flags & FLAG_AT:
        raise RegistrationError("authenticator data has no attested credential")
    # attestedCredentialData: aaguid (16), credentialIdLength (2), credentialId, COSE key.
    length = int.from_bytes(auth_data[53:55], "big")
    if auth_data[55 : 55 + length] != cred:
        raise RegistrationError("credential id differs from the attested one")
    cose = cose_key(auth_data[55 + length :])
    if (
        cose.get(COSE_KTY) != COSE_EC2
        or cose.get(COSE_ALG) != ES256
        or cose.get(COSE_CRV) != COSE_P256
        or cose.get(COSE_X) != point[1:33]
        or cose.get(COSE_Y) != point[33:]
    ):
        raise RegistrationError("attested key is not the ES256 public key sent")
    return origin, point


def registered_rp_id(authenticator: str, origin: str, rp_ids: Sequence[str] = ()) -> str:
    """The RP ID a verified registration was made for (`verify_registration`)."""
    found = assertion_rp_id(b64url_decode(authenticator)[:32], origin, rp_ids)
    return found if found is not None else rp_id(origin)


def well_known(rp_id: str, origins: Sequence[str]) -> dict[str, Any]:
    """`/.well-known/webauthn` of an RP ID's host (WebAuthn L3, section 5.11): the
    origins that may use the RP ID. Its own host's origins need no listing, and
    browsers skip origins without a registrable domain."""
    listed = {o for o in origins if related(o) and rp_id_for_origin(o) != rp_id}
    return {"origins": sorted(listed)}


def key_id_for_credential(person: str, credential_id: str) -> str:
    """Key id of a presence key: `k_<person>_` + 8 hex of the credential id's SHA-256."""
    digest = hashlib.sha256(credential_id.encode("ascii")).hexdigest()[:8]
    return f"k_{person.removeprefix('p_')}_{digest}"


def login_challenge(client: str) -> str:
    """The challenge a login assertion's client data names (base64url), to find its
    ceremony; LoginError if the client data is not JSON with a string challenge."""
    try:
        c = json.loads(b64url_decode(client).decode("utf-8"))
    except (TypeError, ValueError) as exc:
        raise LoginError("client data is not base64url JSON") from exc
    if not isinstance(c, dict) or not isinstance(c.get("challenge"), str):
        raise LoginError("client data names no challenge")
    return str(c["challenge"])


def verify_login(
    *,
    origin: str,
    challenge: bytes,
    client: str,
    authenticator: str,
    signature: str,
    public_keys: dict[str, bytes],
    rp_ids: Sequence[str] = (),
) -> str:
    """Check a login assertion (WebAuthn L3, section 7.2) made at `origin` over
    `challenge`, against candidate keys (key id -> 65-byte P-256 point). Its RP ID is
    the origin's host or one of the team's `rp_ids` (decision fe6874c9).

    Returns the id of the key whose signature verifies. Raises LoginError.
    """
    try:
        client_data = b64url_decode(client)
        auth_data = b64url_decode(authenticator)
        sig = b64url_decode(signature)
        c = json.loads(client_data.decode("utf-8"))
    except (TypeError, ValueError) as exc:
        raise LoginError("authenticator, client and signature must be base64url") from exc
    if not isinstance(c, dict) or c.get("type") != "webauthn.get":
        raise LoginError("client data type is not webauthn.get")
    if c.get("challenge") != b64url_encode(challenge):
        raise LoginError("challenge is not the one issued for this login")
    if c.get("origin") != origin:
        raise LoginError("origin is not this node's hosted origin")
    if c.get("crossOrigin") is True or "topOrigin" in c:
        raise LoginError("cross-origin assertions are not accepted")
    accepted = {hashlib.sha256(r.encode()).digest() for r in (rp_id(origin), *rp_ids)}
    if len(auth_data) < 37 or auth_data[:32] not in accepted:
        raise LoginError("rpIdHash is neither the origin's host nor a team RP ID")
    flags = auth_data[32]
    if not flags & FLAG_UP or not flags & FLAG_UV:
        raise LoginError("user presence and verification (UP, UV) are required")
    if flags & FLAG_BS and not flags & FLAG_BE:
        raise LoginError("backup state set without backup eligibility")
    signed = auth_data + hashlib.sha256(client_data).digest()
    for key, point in sorted(public_keys.items()):
        try:
            public_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
            public_key.verify(sig, signed, ec.ECDSA(hashes.SHA256()))
        except (InvalidSignature, ValueError):
            continue
        return key
    raise LoginError("no registered passkey of this team made this signature")
