"""Software WebAuthn authenticator for agatha/v0 test vectors and tests.

It produces assertions as a platform authenticator would (W3C Web
Authentication Level 3, Recommendation of 2026-08-25): authenticator data per
section 6.1 (rpIdHash, flags, big-endian signCount), clientDataJSON per section
5.8.1.1 ({"type","challenge","origin","crossOrigin"} in that order) and an ES256
signature over authenticatorData || SHA-256(clientDataJSON), DER-encoded per
section 6.5.5. ECDSA nonces are deterministic (RFC 6979), so output is
byte-reproducible.

The event-side encoding (docs/spec-questions/0001-key-and-signature-encodings.md):
signature = {"scheme": "webauthn-es256", "key": <key id>,
             "value": b64url(DER signature), "authenticator": b64url(authData),
             "client": b64url(clientDataJSON)}.
Public keys are b64url of the 65-byte uncompressed P-256 point.

A batch signature (spec section 3, "Batch signatures") is one assertion over
SHA-256("agatha/v0:batch:" + ",".join(batch)); every event of the batch carries
the same object with scheme "webauthn-es256-batch" and the list in "batch".

Never use this outside tests and vector generation: a key on disk carries no
human presence (CLAUDE.md, invariant 4).
"""

from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
FLAG_UP = 0x01
FLAG_UV = 0x04
FLAG_BE = 0x08
FLAG_BS = 0x10


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


class SoftAuthenticator:
    """A passkey with a private key derived from a name; signs WebAuthn assertions."""

    def __init__(self, name: str, origin: str = "http://localhost:7340", sign_count: int = 0):
        seed = hashlib.sha256(("agatha-test-presence-key:" + name).encode()).digest()
        scalar = int.from_bytes(seed, "big") % (P256_ORDER - 1) + 1
        self.private_key = ec.derive_private_key(scalar, ec.SECP256R1())
        self.origin = origin
        self.sign_count = sign_count

    def public_key_raw(self) -> bytes:
        return self.private_key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )

    def public_key_b64url(self) -> str:
        return b64url(self.public_key_raw())

    def assert_challenge(
        self,
        challenge: bytes,
        *,
        flags: int = FLAG_UP | FLAG_UV,
        type_: str = "webauthn.get",
        origin: str | None = None,
        rp_id: str | None = None,
        cross_origin: bool = False,
    ) -> tuple[bytes, bytes, bytes]:
        """Return (authenticatorData, clientDataJSON, DER signature) for a challenge."""
        origin = self.origin if origin is None else origin
        rp_id = urlsplit(origin).hostname if rp_id is None else rp_id
        self.sign_count += 1
        auth_data = (
            hashlib.sha256(rp_id.encode()).digest()
            + bytes([flags])
            + self.sign_count.to_bytes(4, "big")
        )
        client = {"type": type_, "challenge": b64url(challenge), "origin": origin,
                  "crossOrigin": cross_origin}
        client_data = json.dumps(client, separators=(",", ":")).encode()
        signed = auth_data + hashlib.sha256(client_data).digest()
        sig = self.private_key.sign(signed, ec.ECDSA(hashes.SHA256(), deterministic_signing=True))
        return auth_data, client_data, sig

    def signature_for(self, event_id: str, key_id: str, **options) -> dict:
        """The `signature` object of a person event with the given id."""
        message = ("agatha/v0:" + event_id).encode()
        challenge = hashlib.sha256(message).digest()
        auth_data, client_data, sig = self.assert_challenge(challenge, **options)
        return {"scheme": "webauthn-es256", "key": key_id, "value": b64url(sig),
                "authenticator": b64url(auth_data), "client": b64url(client_data)}

    def batch_signature_for(self, batch: list[str], key_id: str, **options) -> dict:
        """The `signature` object every event of a batch carries: one assertion over M_B.

        `batch` is used as given (sorted, without repeats, for a valid batch), so that
        vectors can sign malformed lists too.
        """
        message = ("agatha/v0:batch:" + ",".join(batch)).encode()
        challenge = hashlib.sha256(message).digest()
        auth_data, client_data, sig = self.assert_challenge(challenge, **options)
        return {"scheme": "webauthn-es256-batch", "key": key_id, "batch": list(batch),
                "value": b64url(sig), "authenticator": b64url(auth_data),
                "client": b64url(client_data)}
