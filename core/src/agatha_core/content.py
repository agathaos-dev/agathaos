"""Separable content (spec sections 3 and 10): blobs, wrapped scope keys, wrap records.

Free text that may need suppression is encrypted with the key of its scope and
kept outside the event log, on the team log's `content` branch; the event
carries only `content.hash`, `content.cipher` and `content.key_scope`
(docs/spec-questions/0008-separable-content-keys.md, decision 0047).

- Blob: AES-256-GCM, `nonce || ciphertext || tag`, AAD
  `agatha/v0:content:<team>:<key_scope>`; `content.hash` is SHA-256 of the blob.
- Scope key: 32 random bytes, id `ks_` + 32 hex. It is wrapped for each reader
  node's `encryption` key with HPKE (RFC 9180, base mode, DHKEM(X25519,
  HKDF-SHA256), HKDF-SHA256, AES-256-GCM; `cryptography` >= 47), with `info`
  binding team, scope, key scope and recipient.
- Wrap record: canonical JSON signed by the wrapping node's ed25519 key over
  `agatha/v0:wrap:sha256:<hex>`, never a valid event message.

Nothing here is read by the projection (invariant 3); nodes use it.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Mapping
from typing import Any

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hpke
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from agatha_core.canonical import canonical_bytes, parse_json
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.ids import FORMAT, body

CIPHER = "aes-256-gcm"
NONCE_LENGTH = 12
SCOPE_KEY_LENGTH = 32
MAX_PLAINTEXT = 32 * 1024  # canonical plaintext bytes
KEY_SCOPE = re.compile(r"ks_[0-9a-f]{32}")
KEY_ID = re.compile(r"[A-Za-z0-9_.-]{1,128}")
HASH = re.compile(r"sha256:[0-9a-f]{64}")
SUITE = hpke.Suite(hpke.KEM.X25519, hpke.KDF.HKDF_SHA256, hpke.AEAD.AES_256_GCM)
WRAP_FIELDS = ("format", "team", "key_scope", "scope", "recipient", "wrapped")


class ContentError(Exception):
    """Content cannot be written or read; `code` is stable for programs."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# -- scope keys ------------------------------------------------------------------


def new_scope_key() -> bytes:
    return secrets.token_bytes(SCOPE_KEY_LENGTH)


def new_key_scope() -> str:
    return "ks_" + secrets.token_hex(16)


def is_key_scope(value: Any) -> bool:
    return isinstance(value, str) and KEY_SCOPE.fullmatch(value) is not None


# -- blobs -------------------------------------------------------------------------


def content_aad(team: str, key_scope: str) -> bytes:
    return f"{FORMAT}:content:{team}:{key_scope}".encode()


def blob_hash(blob: bytes) -> str:
    return "sha256:" + hashlib.sha256(blob).hexdigest()


def encrypt(
    scope_key: bytes,
    team: str,
    key_scope: str,
    plaintext: Mapping[str, Any],
    nonce: bytes | None = None,
) -> tuple[bytes, dict[str, str]]:
    """The blob and the event's `content` object. Raises ContentError (`too_large`)."""
    data = canonical_bytes(dict(plaintext))
    if len(data) > MAX_PLAINTEXT:
        raise ContentError("too_large", f"content over {MAX_PLAINTEXT} bytes")
    nonce = secrets.token_bytes(NONCE_LENGTH) if nonce is None else nonce
    blob = nonce + AESGCM(scope_key).encrypt(nonce, data, content_aad(team, key_scope))
    return blob, {"hash": blob_hash(blob), "cipher": CIPHER, "key_scope": key_scope}


def decrypt(scope_key: bytes, team: str, content: Mapping[str, Any], blob: bytes) -> dict[str, Any]:
    """The plaintext object of a blob, checked against the event's `content`."""
    if blob_hash(blob) != content.get("hash"):
        raise ContentError("hash_mismatch", "blob does not match content.hash")
    if content.get("cipher") != CIPHER:
        raise ContentError("unknown_cipher", f"unknown cipher {content.get('cipher')!r}")
    try:
        plain = AESGCM(scope_key).decrypt(
            blob[:NONCE_LENGTH], blob[NONCE_LENGTH:], content_aad(team, str(content["key_scope"]))
        )
    except InvalidTag as exc:
        raise ContentError("invalid_tag", "blob does not open with this key") from exc
    value = parse_json(plain)
    if not isinstance(value, dict):
        raise ContentError("not_an_object", "content plaintext is not an object")
    return value


# -- paths on the `content` branch -----------------------------------------------


def blob_path(key_scope: str, hash_: str) -> str:
    if not is_key_scope(key_scope) or HASH.fullmatch(hash_) is None:
        raise ValueError("not a key scope and blob hash")
    return f"scopes/{key_scope}/blobs/{hash_.removeprefix('sha256:')}"


def wrap_path(key_scope: str, recipient: str) -> str:
    if not is_key_scope(key_scope) or KEY_ID.fullmatch(recipient) is None:
        raise ValueError("not a key scope and key id")
    return f"scopes/{key_scope}/wraps/{recipient}.json"


# -- wrapping ----------------------------------------------------------------------


def wrap_info(team: str, scope: str, key_scope: str, recipient: str) -> bytes:
    return f"{FORMAT}:scope-key:{team}:{scope}:{key_scope}:{recipient}".encode()


def wrap_message(record: Mapping[str, Any]) -> bytes:
    digest = hashlib.sha256(canonical_bytes(body(record))).hexdigest()
    return f"{FORMAT}:wrap:sha256:{digest}".encode()


def make_wrap_record(
    team: str,
    scope: str,
    key_scope: str,
    recipient: str,
    recipient_public: bytes,
    scope_key: bytes,
    signing_key: Ed25519PrivateKey,
    signing_key_id: str,
) -> dict[str, Any]:
    """Wrap a scope key for one recipient key and sign the record."""
    info = wrap_info(team, scope, key_scope, recipient)
    wrapped = SUITE.encrypt(scope_key, X25519PublicKey.from_public_bytes(recipient_public), info)
    record: dict[str, Any] = {
        "format": FORMAT,
        "team": team,
        "key_scope": key_scope,
        "scope": scope,
        "recipient": recipient,
        "wrapped": b64url_encode(wrapped),
    }
    signature = signing_key.sign(wrap_message(record))
    record["signature"] = {
        "scheme": "ed25519",
        "key": signing_key_id,
        "value": b64url_encode(signature),
    }
    return record


def is_wrap_record(record: Any) -> bool:
    """Shape only: the fields, a signature object and nothing else."""
    if not isinstance(record, dict) or set(record) != {*WRAP_FIELDS, "signature"}:
        return False
    signature = record["signature"]
    return (
        all(isinstance(record[f], str) for f in WRAP_FIELDS)
        and record["format"] == FORMAT
        and is_key_scope(record["key_scope"])
        and KEY_ID.fullmatch(record["recipient"]) is not None
        and isinstance(signature, dict)
        and signature.get("scheme") == "ed25519"
        and isinstance(signature.get("key"), str)
        and isinstance(signature.get("value"), str)
    )


def verify_wrap_record(record: Mapping[str, Any], public_key: Ed25519PublicKey) -> bool:
    try:
        public_key.verify(b64url_decode(record["signature"]["value"]), wrap_message(record))
    except (InvalidSignature, KeyError, TypeError, ValueError):
        return False
    return True


def open_wrap_record(record: Mapping[str, Any], private_key: X25519PrivateKey) -> bytes:
    """The scope key in a record addressed to `private_key`. Raises ContentError."""
    info = wrap_info(record["team"], record["scope"], record["key_scope"], record["recipient"])
    try:
        key = SUITE.decrypt(b64url_decode(record["wrapped"]), private_key, info)
    except (InvalidTag, ValueError) as exc:
        raise ContentError("invalid_wrap", "wrap record does not open with this key") from exc
    if len(key) != SCOPE_KEY_LENGTH:
        raise ContentError("invalid_wrap", "wrapped value is not a scope key")
    return key


def record_file_bytes(record: Mapping[str, Any]) -> bytes:
    """A wrap record as stored: canonical form plus a trailing newline."""
    return canonical_bytes(dict(record)) + b"\n"


# -- node encryption keys --------------------------------------------------------


def encode_private_key(key: X25519PrivateKey) -> str:
    return b64url_encode(key.private_bytes_raw())


def decode_private_key(text: str) -> X25519PrivateKey:
    return X25519PrivateKey.from_private_bytes(b64url_decode(text.strip()))


def public_key_b64url(key: X25519PrivateKey) -> str:
    return b64url_encode(key.public_key().public_bytes_raw())
