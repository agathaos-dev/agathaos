# 0149. Passkey and link fixes on a hosted node

- Status: Accepted
- Date: 2026-10-29
- Source: Agatha task "Passkey and link fixes found while registering the
  Render server" (`sha256:3486282d…`), session `sha256:3db8d720…`.

## Context

Registering the server on Render (`docs/dogfood/hosted.md`, sections 4 and 5)
hit four problems: a LastPass passkey whose `getPublicKey()` answered null;
`#c=` links printed by a hosted node, which `/api/web/session` refuses with 403
while the page said "used already or expired"; `key request --presence` on the
hosted node refusing because the person had a localhost passkey; and no CLI for
`key.revoked`.

## Decision

- **Public key from the attestation.** When `getPublicKey()` is missing or
  answers null, or `getAuthenticatorData()` is missing, `web/src/webauthn.ts`
  reads `authData` from `attestationObject` (a minimal CBOR reader) and builds
  the P-256 SPKI from the COSE key of the attested credential data. The node is
  unchanged: it still checks that SPKI against the COSE key in `authData`. The
  fixture is a recorded Chrome registration from py_webauthn's tests
  (`web/src/fixtures/attestation-none.json`); a node test verifies it with the
  SPKI the page builds.
- **Links on a hosted node.** `open_page` prints `<hosted>/<page>` and "sign in
  with your passkey there", and issues no code; invitations keep theirs. The
  page maps a 403 from `/api/web/session` to a "hosted" message with a link to
  the same path without the code, where the sign-in page shows.
- **Passkeys that count on a hosted node.** A passkey is bound to its RP ID, and
  the log does not record it. The node counts a registered presence key as
  usable at its origin when it holds the key's credential (created or learned
  at that origin) or a valid person event signed with it carries an assertion
  made at that origin. Others are named, and a new passkey is created without
  `--new`.
- **`agatha key revoke --key K`** drafts `key.revoked` after
  `agatha_node.members.check_action`, the check the Settings page uses. No MCP
  tool gains it (invariant 5; `node/tests/test_mcp.py`).

## Alternatives considered

- *Have the node derive the key from `authenticator` when `public_key` is
  absent.* Changes the API for one client quirk; the page can do it.
- *Record each passkey's RP ID in `key.registered`.* A spec change for what the
  log already shows through signed assertions.
- *Keep refusing and only reword the message.* Leaves `--new` as a trap for
  every person moving to the domain.

## Consequences

- A person moving to the domain gets a passkey there with one command; `--new`
  is needed only for a second passkey at the same host.
- A registered passkey that never signed anywhere counts as not usable at the
  hosted origin, so the node may offer a new one for a person who already has
  one there but never used it; the extra passkey is harmless and revocable.
- On a hosted node no CLI command issues a web-session code, so nothing waits
  unused in `web-codes/`.
- The page's CBOR reader covers WebAuthn's definite-length subset only; an
  attestation in another form fails with a clear error instead of a wrong key.
