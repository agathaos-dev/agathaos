# 0130. A node learns passkeys registered through another node

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha session `sha256:83a6aaea…` on task "Sign from your own
  node" (`sha256:97e8539e…`), item 2. This also covers the earlier task
  proposal `c97b63c9`.

## Context

- **A node signs only with passkeys in its own map.** Sign options and the
  signature routes (single and batch) look up the credential id in the node's
  credential map, `[credentials.<id>]` in `config.toml`. Only registrations
  made on that node fill the map.
- **The log holds no credential ids, on purpose.** It holds the key id
  `k_<person>_<8 hex of SHA-256(credential id)>` and the public key (decision
  0036). So the maintainer's second computer could not sign, even with a security key
  registered at the first computer, or with an iCloud Keychain passkey that works at any
  `localhost`. Neither could a newcomer's node with a passkey registered
  elsewhere (decision 0066, "Limits").

## Decision

- **Sign options** (single and batch): when the map holds no registered,
  unrevoked passkey of the draft's person, but the log holds an active
  presence key of theirs, the node answers `allowCredentials: []`. Passkeys
  are discoverable credentials (decision 0036), so the browser offers the
  ones it holds for the RP ID. `web/src/webauthn.ts` passes an empty list as
  it is. When the person has no passkey anywhere, the node still answers 409.
- **The signature routes** (single and batch), for a credential id not in the
  map:
  1. It must be canonical base64url of 1 to 1023 bytes (WebAuthn L3, section
     4), or the node answers 403.
  2. The node computes `key_id_for_credential(person, id)` for the draft's
     person.
  3. That key must be a registered, unrevoked presence key of that person, or
     the node answers 403 and stores nothing.
  4. The node reads its public key from the event that registered it
     (`registered_by`: a `key.registered`, or the `initial_key` of
     `team.created`).
  5. The event is signed with that key id and stored. Core verifies the
     signature against the key's registered public key, as for any event
     (docs/ARCHITECTURE.md, invariant 1).
  6. The map keeps the credential `{key, person, public_key}` only once core
     stores an event it signed as valid, and not as a duplicate (core does not
     check a duplicate's signature). For a batch, one such event is enough.
- **A credential already in the map** is held to the same rule. Its key must be
  a registered, unrevoked presence key of the draft's person in this team's
  log, or the node answers 403 before storing anything. With an empty
  `allowCredentials`, the browser may offer one of this node's passkeys that
  belongs to another team, or a revoked one. Before this decision, signing with
  a revoked passkey in the map stored an invalid event.
- **A team creation** has no log, so it never learns a passkey.

## Alternatives considered

- **Credential ids in the log**: decision 0036 keeps them out (they link a
  person's authenticators across sites), and the spec does not carry them.
- **Learn at sync**: impossible, since the log has no credential ids.
- **A separate learning ceremony**, an assertion over a fixed challenge: one
  more prompt. The signature of the first real draft does the same job.
- **Verify the assertion in the node before storing the event**: that repeats
  core's verification (invariant 1). Storing first and keeping the credential
  only on a valid result gives the same outcome. A wrong signature from a
  known key is stored invalid, as it already was for a credential in the map
  (invariant 2).
- **Always ask for discoverable credentials**: the browser would then list
  every passkey for RP ID `localhost`, other teams' and other people's
  included, even when the node knows the right one. Listing the known ones
  first, as today, keeps the usual prompt short.

## Consequences

- The maintainer's second computer, or any node of a person, signs with any of their
  passkeys registered in the log, at its first signature.
- **Collisions.** The key id keeps only 32 bits of the credential id's hash.
  An unknown credential id whose hash prefix matches a registered key maps to
  that key, but its signature must still verify against that key's public
  key. So a collision forges nothing; at most it stores an invalid event.
- **Limit.** A node that knows some of a person's passkeys lists only those.
  A passkey registered elsewhere is offered there only after the known ones
  are revoked, or the map entries removed. The Settings "Limits today" note
  says so.
- With an empty `allowCredentials`, the browser offers every discoverable
  passkey for `localhost`. Picking another person's or another team's gets a
  403, and nothing is stored.
- Covered by `node/tests/test_key_requests.py`: an empty map signs and
  learns, alone and in a batch; revoked, unregistered and malformed
  credentials are refused before anything is stored; a wrong signature is not
  learned. Also by `node/tests/test_e2e_own_node.py`, where the maintainer's second
  computer signs with the Mac's passkey.
