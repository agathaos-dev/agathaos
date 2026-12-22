# 0047. Separable content: registered X25519 node keys, HPKE-wrapped initiative keys, history-free `content` branch

- Status: Accepted
- Date: 2026-10-22
- Source: Agatha decision `sha256:b776be88fa501d29b56295bf58b0cb21386649b8dd1241fa61c5367dee65afc2`
  (proposed by the "Session summaries" session), signed by p_example with choice 0
  in `sha256:f7dbd9f64b67385323b239e17ac5396daaf146b13b5c4c7d57254fad95d3c610`.
  Resolution 9 of 2026-10-22. Design: `docs/spec-questions/0008-separable-content-keys.md`.

## Context

SPEC section 3 said that suppressible free text is encrypted with the key of
its scope, stored outside the log and addressed by its hash, and that
suppression destroys the key. It did not say what a scope key is, how nodes
get it, which cipher is used, or where ciphertext lives. Node keys are ed25519
signing keys. Resolution 9 asked for one key per initiative scope, wrapped for
each member node, and for session summaries now.

`cryptography` 50.0.2 (pinned, decision 0027) offers X25519 and HPKE (RFC 9180,
`cryptography.hazmat.primitives.hpke`, since 47.0.0: single-shot, base mode,
output `enc || ct`, an `info` parameter, no AAD parameter). It has no
Ed25519-to-X25519 conversion (cryptography.io, checked 2026-10-22). libsodium's
documentation still recommends distinct keys for signing and for encryption,
even though joint use of Ed25519 and an X25519 KEM is proven secure (IACR
ePrint 2021/509).

GitHub keeps commits removed by a force push in cached views until GitHub
Support runs a garbage collection (GitHub Docs, "Removing sensitive data from a
repository", checked 2026-10-22).

## Decision

- Each node has a separate X25519 **encryption key**. Its person registers it
  with `key.registered` (new `key_class` `encryption`, `data.node` naming the
  node), signed with the passkey. It never signs. The catalog gains the class,
  and SPEC sections 3, 4, 10 and 11 describe it.
- A **scope key** has 32 random bytes and the id `ks_` + 32 hex digits. It is
  created by the first node that needs to encrypt content in an initiative.
  It is wrapped with HPKE (DHKEM(X25519, HKDF-SHA256), HKDF-SHA256,
  AES-256-GCM) for the encryption key of every **reader**: a person holding
  `admin`, `decider`, `dev` or `observer` in the team or in the initiative. The
  `info` binds team, scope, key scope and recipient. Each **wrap record** is
  signed by the wrapping node's ed25519 key over `agatha/v0:wrap:sha256:<hex>`,
  so it can never pass for an event signature.
- **Blobs** are encrypted with AES-256-GCM: `nonce || ciphertext || tag`, with
  AAD `agatha/v0:content:<team>:<key_scope>`. `content.hash` is the SHA-256 of
  the blob, and `content.cipher` is `aes-256-gcm`.
- Blobs and wrap records live on the log repository's `content` branch, under
  `scopes/<key_scope>/{blobs,wraps}/`. The branch is kept **without history**:
  one commit without parents, replaced with a lease on every change. Nodes merge
  it as a union. They drop suppressed scopes, malformed paths, blobs that do
  not match their name and records that do not verify. Of two records at one
  path, they keep the smaller SHA-256.
- **Suppression** (`content.suppressed`) makes every node refuse to decrypt.
  Each node deletes the scope's files locally and on the branch, then expires
  reflogs and runs gc on its log clone. A scope key is never stored unwrapped,
  so deleting its wrap records removes the key from that node.
- The reference implementation writes HPKE out from RFC 9180, so that a fixed
  ephemeral key gives reproducible vectors. The vector tests open the result
  with `cryptography`'s HPKE as well.

## Alternatives considered

- Derive the X25519 key from the ed25519 node key: no registration and no
  catalog change. Rejected because it uses one key for two purposes, needs a
  conversion that `cryptography` lacks, offers no rotation without a new node
  identity, and has no post-quantum path.
- A separate key bound only by a statement signed with the node key, kept on
  the branch: no catalog change. Rejected because the key would not be in the
  log or the projection, revocation would follow only the node key, and a
  machine rather than its person would decide what it reads.
- A `content/` directory on the log's `main` branch with normal history.
  Rejected because history keeps every wrap record, so suppression would not
  destroy any key.
- Wrapped keys as events: rejected because events are immutable (invariant 2),
  which is the same problem.

## Consequences

- Each node needs one more passkey signature: `agatha key register
  --encryption`.
- A newcomer gets wraps of every key that a node can open at that node's next
  sync, so it reads past summaries of its initiatives.
- Removing a reader retires the scope's keys for new content. It does not take
  back what that reader already read.
- Residual copies that suppression cannot reach:
  - GitHub's unreachable objects, until GitHub Support runs a garbage
    collection;
  - clones of nodes that have not synced;
  - backups.
- A full purge also needs every reader to rotate its encryption key. That is
  documented, not automated (question for the maintainer in the spec question).
- Hosted mode can serve the same formats with real deletes.
- `git gc --prune=now` runs once per suppression. If another process writes
  objects into the same log clone at that moment, those objects can be lost.
