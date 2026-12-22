# 0008. Separable content: initiative keys, wrapping and suppression

- Status: Closed. The maintainer signed alternative 0 of Agatha decision
  `sha256:b776be88…` in `sha256:f7dbd9f6…` (2026-10-22); recorded as decisions
  0047 and 0048 and implemented in the same PR, with SPEC, catalog and vectors.
  Questions 1 to 3 below are open in Agatha: proposed to the maintainer on 2026-10-27
  (phase 6) as decision
  `sha256:59a64e13d5a6311c962f6dd110b70fb5a51d070cd65d922a4ef5a3448a88a7d9`,
  alternative 0 recommended (what decision 0048 implemented). This file is
  frozen (see the README). Written as 0007 and renumbered to 0008 when
  `0007-inbox-items.md` (#14) reached `main`.
- Found in: phase 3 report, question 2. Resolution 9 of 2026-10-22: implement
  session summaries now, with one key per initiative scope wrapped for each
  member node.
- Pinned by: `spec/vectors/content.json`,
  `spec/vectors/projection/session_summary_suppression.json`,
  `core/tests/test_content.py`, `node/tests/test_summaries.py`.

As built, two details are stricter than the proposal below: the merge also
drops wrap records that do not verify (so a planted record cannot win a path),
and a node only deletes files that were in the snapshot it merged from (so a
summary sealed by another process during a round survives).

## What SPEC says and what is missing

SPEC section 3 ("Separable content"): suppressible free text is encrypted with
the key of its scope and stored outside the event log, addressed by its hash.
The event carries only `content.hash` (SHA-256 of the ciphertext),
`content.cipher` and `content.key_scope`. Suppression destroys the scope key and
deletes the ciphertext; the event and its id do not change. Section 10 (storage): ciphertext
is not stored under `events/`. Catalog: `content.suppressed {key_scope}`, signed
by a person with `admin` in the team scope.

SPEC does not yet define:

- what a scope key is, and who creates it and when;
- how members get the key, given that node keys are ed25519 signing keys;
- the cipher, the ciphertext layout and what `content.*` hold;
- where ciphertext and keys live and how they reach other nodes;
- what "destroys the key" means when several nodes hold it.

This file proposes answers. Section "The choice" lists the alternatives of the
one architecture choice that needs a signature. Everything else follows from
SPEC, from resolution 9 and from the recommended alternative.

## Proposal

### 1. Scope keys

- A **scope key** is 32 random bytes. Its id is `key_scope = "ks_" + 32
  lowercase hex chars` (128 random bits). This is a plain string, so the
  projection treats it as opaque, as today.
- The **scope** of a key is an initiative id (resolution 9). The same rules hold
  for scope `team`, which later carries team-level content such as decision
  rationale. For now only session summaries are written: a session's scope is the
  initiative of its task. Every task has one, because `task.created` and
  `task.proposed` require `initiative`.
- An initiative can have several scope keys over time: one per rotation or
  suppression, plus any created concurrently. Each `content` names the key it
  used.
- **Who creates it, and when:** the node that first needs to encrypt content in
  that scope, at that moment, with no person involved. Today that node belongs
  to the person whose agent ends a session with a summary. No event is emitted:
  creating a key confers no authority and decides nothing. It only implements
  "encrypted with the key of its scope". An agent never waits for a passkey
  here.
- **Readers of a scope:** persons who hold `admin`, `decider`, `dev` or
  `observer` in the team scope or in that initiative (`client` is excluded, see
  question 1). They read through their nodes' registered, unrevoked encryption
  keys (section 2). A node computes readers from the projection's `roles` and
  `keys` documents. It reads state and recomputes nothing.
- **Usable key for new content in scope S:** a scope key of S that this node can
  unwrap, that is not in `suppressed_scopes`, and whose recipients are all still
  readers of S. If several qualify, the node takes the smallest `key_scope`, so
  that nodes agree after concurrent creation. If none qualifies, the node creates
  a new key and wraps it for every reader's encryption key, including its own.
- The node never stores a scope key unwrapped. It unwraps the key each time from
  its own wrap record (unwrapping is one X25519 operation and one HKDF). So
  deleting the wrap records removes the key from that node.

### 2. Node encryption keys

Node keys are ed25519 keys and can only sign. Wrapping needs a key-agreement key.
`cryptography` 50.0.2, the version pinned by `core` and `node` (decision 0027),
provides X25519 and HPKE (RFC 9180, `cryptography.hazmat.primitives.hpke`,
added in 47.0.0). It has no Ed25519-to-X25519 conversion: the X25519 page does
not mention Ed25519 (checked on cryptography.io on 2026-10-22).

**Recommended: a separate X25519 key per node, registered in the log.**

- Each node generates an X25519 key pair. The private key goes to
  `<home>/keys/<node>.x25519` (mode 600, like the ed25519 key).
- The person registers the public key with `key.registered`:
  `{key: "k_<node>_x25519", key_class: "encryption", person, public_key
  (base64url of the 32 raw bytes), node}`. The person's passkey signs it in the
  same draft flow as the node key (decision 0036). `agatha` creates both drafts
  when it registers a node. An existing node creates one extra draft.
- An `encryption` key matches no actor kind's `key_class`, so it can never sign
  an event (structural check 4). `key.revoked` revokes it. It belongs to one
  node (`data.node`) and one person (`data.person`).
- A wrap is accepted only for a recipient key that is registered, unrevoked and
  of class `encryption`, and whose person is a reader.

Reasons:

- Key separation: one key signs, another agrees keys. libsodium's documentation
  says that using distinct keys for signing and for encryption "is still highly
  recommended", even though joint security of Ed25519 and an X25519 KEM has been
  proven (Thormarker, IACR ePrint 2021/509).
- The log stays the only source of truth for keys. The projection lists them,
  the web Settings page shows them, and revocation already works.
- A person, not a node, decides which machines can read the team's free text.
- The encryption key can be rotated without changing the node's identity. That
  is what a full purge needs (section 7).
- Crypto agility: the registration can later carry a hybrid post-quantum key.
  HPKE in `cryptography` already offers `MLKEM768_X25519` (X-Wing). A key derived
  from ed25519 can never do that.

Cost: `enums.key_class` gains `encryption` (SPEC, catalog and vectors change;
invariant 6), and each node needs one passkey signature.

### 3. Wrapping a scope key for a node

- HPKE (RFC 9180), single-shot, base mode, with the suite DHKEM(X25519,
  HKDF-SHA256), HKDF-SHA256 and AES-256-GCM. In `cryptography`:
  `Suite(KEM.X25519, KDF.HKDF_SHA256, AEAD.AES_256_GCM)`. `encrypt` returns
  `enc || ct` (cryptography.io, HPKE page).
- `info = "agatha/v0:scope-key:" + team + ":" + scope + ":" + key_scope + ":" +
  recipient` (UTF-8), where `recipient` is the recipient's key id. A record
  copied to another team, scope, key or recipient does not open.
- **Wrap record**, one per (scope key, recipient), stored in canonical form
  (section 3 of SPEC) plus a trailing newline:

  ```json
  {"format": "agatha/v0", "team": "...", "key_scope": "ks_...", "scope": "<initiative id | team>",
   "recipient": "k_<node>_x25519", "wrapped": "<base64url enc||ct>",
   "signature": {"scheme": "ed25519", "key": "k_<wrapping node>", "value": "..."}}
  ```

  The signature covers `"agatha/v0:wrap:" + "sha256:" + hex(SHA-256(B))`, where
  B is the canonical body without `signature`. A different prefix from events
  means a wrap signature can never pass as an event signature, or the reverse.
- A wrap record is accepted only if its signature is valid by a registered,
  unrevoked `node` key whose person is a reader of `scope`, and its recipient
  passes the check in section 2. HPKE base mode does not authenticate the
  sender. Without the signature, anyone with write access to the log repository
  could plant a scope key they know and read every later summary.

### 4. Content encryption

- Plaintext: canonical JSON `{"kind": "session.summary", "text": "..."}`, at
  most 32 KiB after redaction. `kind` leaves room for other content (decision
  rationale, comments) without changing the format.
- AEAD: AES-256-GCM with a random 96-bit nonce. `blob = nonce || ciphertext ||
  tag`. `AAD = "agatha/v0:content:" + team + ":" + key_scope`.
- `content = {"hash": "sha256:" + hex(SHA-256(blob)), "cipher": "aes-256-gcm",
  "key_scope": "ks_..."}`. This matches SPEC section 3 and the cipher name the
  `suppression_keeps_state` vector already uses.
- Random nonces under one key are safe up to 2^32 blobs (NIST SP 800-38D,
  8.3). A scope holds summaries in the thousands at most. Even so, a node treats
  a key with 2^20 blobs as no longer usable (section 1).
- Order of operations: redact the summary with the gateway's rules, then encrypt
  it, write the blob to the local content store, emit `session.ended` with
  `content`, and sync. Plaintext never reaches the log, the projection tables or
  the outbox. If the daemon is down, the outbox draft holds the `content` fields
  and the blob is already in the local store.

### 5. Where it lives and how it syncs

On a branch named `content` of the team log repository, outside `events/`, kept
**without history**: the branch is always one commit with no parent.

```
scopes/<key_scope>/wraps/<recipient key id>.json
scopes/<key_scope>/blobs/<hex of SHA-256(blob)>
```

- Each node keeps a local copy in `<home>/teams/<team>/content/` with the same
  layout, which is what it reads from.
- **Sync round**, run after the event sync so that suppressions are known:
  1. Fetch `content`.
  2. Take the union of the remote tree and the local files.
  3. Drop every scope in `suppressed_scopes`, and every blob whose name does
     not match its hash.
  4. If two wrap records share a path, keep the one with the smaller SHA-256.
     Both are valid wraps of the same key.
  5. If the result differs from the remote, commit it with no parent and push
     with `--force-with-lease=content:<fetched sha>`. If the push is rejected,
     start again from step 1. The event sync uses the same loop.
  6. Write the result to the local copy.
- Deletions are driven by the log (`content.suppressed`), not by the branch. A
  node that missed a deletion and pushes a scope back loses it at the next
  round of any node that has seen the suppression.
- Integrity: blobs are checked against `content.hash` in a signed event, and
  wraps are signed. Availability is not protected: anyone with write access to
  the log repository could delete files, just as they could stop syncing.
- Hosted mode (phase 8) can provide the same store through the server with real
  deletes. The formats do not change.

Why not `content/` on `main`: git history would keep every wrap record after
suppression. Any member's X25519 private key, together with the history, would
recover the key, even on honest nodes. Suppression would only be cosmetic. Why
not in the log: events are immutable (invariant 2), so the same problem holds
and it gets worse.

### 6. Reading: `agatha_task_context`

- **Projection (core):** a session document gains `content` (`hash`,
  `key_scope`, `suppressed`), taken from the `content` of its `session.ended`,
  the way decisions and tasks already expose theirs (`_content_doc`). This is
  the only core projection change, and it gets a projection vector.
- **Node:** for each session of the task that has `content`:
  - if the content is suppressed: `"summary": {"state": "suppressed"}`;
  - otherwise the node finds its own wrap record, checks it, unwraps the key,
    reads the blob, checks its hash and decrypts it:
    `"summary": {"state": "available", "text": "..."}`;
  - if the wrap or the blob is missing or fails a check: `"summary": {"state":
    "unavailable", "reason": "no_key" | "no_ciphertext" | "invalid"}`.
- Decryption happens only on the member's node, for its own person's agents and
  web app. Decrypted text is never stored.

### 7. Suppression

- An admin signs `content.suppressed {key_scope}` with a passkey. The catalog
  does not change.
- **Projection:** every content with that `key_scope` shows `suppressed: true`,
  and the scope is listed in `suppressed_scopes`. No other state changes, and no
  event or id changes. The existing `suppression_keeps_state` vector covers
  decisions; a new one covers a session summary.
- **Every node,** once the projection lists the scope, does the following:
  - refuses to decrypt that scope, even where files remain;
  - deletes `scopes/<key_scope>/` locally, which removes the key from that node
    (section 1);
  - removes the scope from the `content` branch at its next sync;
  - expires reflogs and runs `git gc --prune=now` in its log clone, so the old
    branch commits leave its disk.
- New content in that initiative uses a new scope key, because the suppressed
  one is no longer usable.
- **How it is observable:**
  - the `content.suppressed` event in the log, with its signer;
  - `suppressed: true` in the projection and in every view that shows the
    content (task, session, decision, `agatha_task_context`);
  - the absence of `scopes/<key_scope>/` on the `content` branch;
  - `agatha content status`, which lists scopes with their blobs and wraps and
    flags any file of a suppressed scope still on this node.
- **Limits, stated rather than hidden:**
  - GitHub keeps commits removed by a force push reachable through cached views
    until GitHub Support runs a garbage collection (GitHub Docs, "Removing
    sensitive data from a repository").
  - Clones of nodes that have not synced, and backups, keep their copies.
  - A wrap record is only usable together with a reader node's X25519 private
    key.
  - A **full purge** needs both GitHub Support and a rotation of every reader's
    encryption key: a new `key.registered`, `key.revoked` for the old key, and
    deletion of the old private key. It is documented, not automated, in this
    PR.
- Not proposed now: a per-node attestation event (for example a system
  `content.destroyed`) that shows which nodes have deleted their copy. It would
  need a new type.

### 8. Membership changes

- **New reader or new encryption key:** any node that can unwrap a usable key
  of the scope wraps it for the newcomer at its next sync.
- **Reader removed** (role revoked, person's key revoked): the scope's existing
  keys stop being usable, and the next content uses a new key. Content written
  before stays readable to whoever had unwrapped it. Only suppression takes that
  back.

### 9. When summaries are recorded

- Trace levels 2 and 3 record a summary; level 1 records no free text. Decision
  0011 left the contents of levels 1 and 2 open (see question 2).
- Capture: `agatha_end_session(summary="")` (MCP) and `agatha session end
  --summary TEXT | --summary-file PATH` (CLI). The `SessionEnd` hook ends a
  session that is still open, without a summary (resolution 8). The context the
  `SessionStart` hook injects asks the agent to end the session with
  `agatha_end_session` and a summary of what was done, what was discarded and
  what is left.
- If the node has no registered encryption key, the session still ends. The tool
  answers that the summary was not recorded and gives the command that creates
  the registration draft.

### 10. Changes to SPEC, catalog and vectors (invariant 6)

Under the recommended alternative, in this task's PR:

- `spec/schemas/catalog.json`: `enums.key_class` gains `encryption`. The core
  copy stays byte-identical. No new event type, and no new actor kind.
- SPEC section 3, "Separable content": cipher, blob layout, AAD, the
  `key_scope` format, the plaintext form, and wrap records with the HPKE suite
  and `info`.
- SPEC section 4: the `encryption` key class (X25519, belongs to one node, never
  signs).
- SPEC section 10 (storage): the `content` branch, its layout, the no-history rule and the
  merge rule.
- Vectors:
  - structural: a valid `key.registered` of class `encryption`, and an event
    signed with an `encryption` key, which is invalid;
  - new `content.json`: a fixed key, nonce and plaintext give a blob and its
    hash; a recorded wrap and a fixed recipient private key give the scope key;
    a wrap record signature;
  - projection: a session summary, then its suppression.
- `spec/reference/`: `agatha_ref.py` accepts `encryption` keys and checks the
  content vectors. The generators produce the new vectors, and are run again
  with `gen_vectors.py` and `gen_phase1_vectors.py`.

## The choice

Agatha decision, scope `team`. The alternatives are listed in the order
proposed; index 0 is recommended.

0. **Separate X25519 key per node, registered by its person** (`key.registered`,
   new `key_class` `encryption`, signed with the passkey). Scope keys are wrapped
   with HPKE; wrap records and ciphertext live on a `content` branch of the log
   repository without history. Sections 1 to 10 above.
1. **Derive each node's X25519 key from its ed25519 key.** The public key is
   converted with the birational map u = (1 + y) / (1 − y) mod 2^255 − 19; the
   private key is the first 32 bytes of SHA-512(seed). Same wrapping and branch.
   - For: no registration, no catalog change, and existing nodes work at once.
   - Against: one key for two purposes. It is proven jointly secure
     (ePrint 2021/509), but libsodium and Tor advise against it. `cryptography`
     has no conversion, so it means hand-written field arithmetic or a new
     dependency (PyNaCl). The encryption key cannot be rotated without a new node
     identity, so no full purge is possible. There is no post-quantum path.
2. **Separate X25519 key, bound by a statement signed with the node key** and
   kept on the `content` branch.
   - For: no catalog change and no passkey ceremony.
   - Against: keys live outside the log, so the projection and the Settings page
     do not show them. Revocation only follows the node key. A machine decides
     what it may read, not its person. It adds a second signed-record format to
     specify.
3. **Registered X25519 key as in 0, but wrap records and ciphertext in a
   `content/` directory on the log's `main` branch** with normal history.
   - For: the existing sync works unchanged, with no force-push.
   - Against: git history keeps every wrap record, so after suppression any
     reader node can still recover the key. Suppression becomes a flag rather
     than a destruction.

## Questions for the maintainer (besides the decision)

1. **`client` readers.** Should a person with only the `client` role read
   session summaries? Proposed: no.
2. **Trace levels.** Should summaries be recorded at levels 2 and 3 only (level 1
   records no free text)?
3. **Full purge.** Is it enough to document encryption key rotation plus GitHub
   Support for now, or do you want `agatha content purge <key_scope>` in this PR?

## Tests to write after the signature (tests first)

- `core`: encrypt and decrypt round trip; wrong AAD or a tampered blob fails;
  HPKE wrap and unwrap; `info` binds team, scope, key and recipient; wrap record
  signature, including the domain-separation prefix; the content vectors.
- Projection: a session doc carries the `content` of its `session.ended`.
  Suppression leaves every other part of the state equal.
- Node: a redacted summary is the only plaintext encrypted, and no fake secret
  from the corpus reaches the blob, the log, the outbox or the tables. Two nodes
  (two homes, one bare log remote): A writes a summary and B reads it through
  `agatha_task_context`. A third node registered later gets a wrap at the next
  sync. Concurrent pushes to `content` both survive. After `content.suppressed`:
  the summary is `suppressed` on both nodes, the scope's files are gone locally
  and from the branch, event ids and the rest of the projection are unchanged,
  and the next summary in that initiative uses a new `key_scope`.
