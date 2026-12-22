# 0001. Encodings of public keys, the initial key and webauthn-es256 signature fields

- Status: Resolved by the maintainer on 2026-10-22: adopted as proposed.
- Found in: phase 1 (crypto, validate)
- Pinned by: `core/tests/test_crypto.py`, `core/tests/test_validate.py`, `spec/vectors/webauthn.json`

## Ambiguity

SPEC section 3 lists the fields of a webauthn-es256 signature (`scheme`, `key`,
`value`, `authenticator`, `client`) and section 4 the data of `key.registered`
(`key`, `key_class`, `person`, `public_key`) and of `team.created`
(`initial_key`), but not how bytes are encoded, nor the shape of `initial_key`.
`docs/specs/04-decisions-inbox.md` says the presence key is "COSE → raw P-256".

## Implemented (conservative) reading

- All byte strings are base64url without padding, canonical (no stray bits).
- `signature.value`: for ed25519 the 64-byte signature; for webauthn-es256 the
  DER `Ecdsa-Sig-Value` returned by the authenticator (WebAuthn L3 section 6.5.5).
- `signature.authenticator`: authenticatorData bytes.
- `signature.client`: clientDataJSON bytes, exactly as signed.
- `public_key`: 32 raw bytes for `node` keys (ed25519); the 65-byte uncompressed
  SEC1 point for `presence` keys (P-256). Any other length is invalid.
- `team.created.data.initial_key` is an object `{"key", "public_key"}`; its key
  class is `presence` and its person is the event's `actor.person`.
  `team.created` is signed by that key, so the key needed to check its signature
  comes from the event itself.

## Proposed SPEC wording (section 3, after the schemes table)

> Byte strings are encoded as base64url without padding. For webauthn-es256,
> `value` is the DER-encoded ECDSA signature, `authenticator` the
> authenticatorData and `client` the clientDataJSON, each as returned by the
> authenticator. In `key.registered` and `team.created.initial_key`,
> `public_key` is the raw ed25519 key (32 bytes) for `node` keys and the
> uncompressed P-256 point (65 bytes) for `presence` keys.
> `initial_key` is `{"key": <key id>, "public_key": <bytes>}`, a presence key of
> the actor.

## Proposed vectors

`spec/vectors/webauthn.json` (added in phase 1) already uses this encoding.

## Resolution

Resolved by the maintainer on 2026-10-22: adopt the proposed wording. SPEC
section 3 now states the encodings after the schemes table; the existing
`spec/vectors/webauthn.json` already pins them. No code change (decision 0040).
