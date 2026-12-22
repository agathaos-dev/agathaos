# 0002. Relying party ID for webauthn-es256

- Status: Resolved by the maintainer on 2026-10-22: the RP ID is the exact host of the origin; cross-origin assertions are invalid; the counter is not checked.
- Found in: phase 1 (crypto)
- Pinned by: `core/tests/test_crypto.py::test_rejected_assertions` (`webauthn_rp_id`)

## Ambiguity

SPEC section 3 requires the challenge, type, origin and UP/UV checks, but not
the `rpIdHash` check of W3C WebAuthn L3 section 7.2, and the team declares only
`webauthn_origins`, not an RP ID. WebAuthn allows the RP ID to be the origin's
host or a registrable suffix of it, so it cannot be derived uniquely.

Also unspecified: `crossOrigin` / `topOrigin` in clientDataJSON, the BE/BS
consistency check, and the signature counter.

## Implemented (conservative) reading

- `rpIdHash` MUST equal SHA-256 of the host of the matched origin (no suffixes).
- `crossOrigin: true` or any `topOrigin` is rejected.
- BS set without BE is rejected (WebAuthn L3 section 7.2).
- The signature counter is not checked: it needs per-credential state outside
  the event, and synced passkeys report 0.

## Proposed SPEC wording (section 3)

> The RP ID is the host of the origin in `client`; `rpIdHash` MUST equal its
> SHA-256. Assertions with `crossOrigin` true or a `topOrigin` are invalid.
> The signature counter is not checked.

Alternative: add `webauthn_rp_id` to `team.created` and check against it.

## Proposed vectors

`spec/vectors/webauthn.json`: a case with an RP ID that is a parent domain of
the origin host (rejected), and a cross-origin case (rejected).

## Resolution

Resolved by the maintainer on 2026-10-22: the RP ID is the exact host of the
origin in `client` (never a registrable suffix); `crossOrigin` true or a
`topOrigin` makes the assertion invalid; the signature counter is not checked.
No `webauthn_rp_id` field is added to `team.created`. SPEC section 3 says so, and
also that BS MUST NOT be set without BE (the implemented reading, already
pinned by the `backup_state_without_eligibility` vector). The two proposed
vectors were already in `spec/vectors/webauthn.json` (`rp_id_parent_domain`,
`cross_origin`). No code change (decision 0040).
