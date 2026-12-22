# 0106. Batch person signatures: webauthn-es256-batch

- Status: Accepted
- Date: 2026-10-25
- Source: the maintainer's choice of batch signatures in the phase 6 plan, which
  approved this change of the event format (docs/ARCHITECTURE.md, invariant 6); Agatha
  session on task "Batch signatures: spec and core"
  (`sha256:b03e99704ab60c26752eb2904be41772ba4d0517c59c5c565954baa3aad30b9d`)

## Context

Every person event costs one passkey gesture (Touch ID): the WebAuthn challenge
of `webauthn-es256` is SHA-256 of `agatha/v0:<id>`, one event id. Drafts are
chained, so creating an initiative with its tasks, or signing the decisions of
an inbox, takes one gesture per event. Phase 6 adds task briefs, decision links
and questions as decisions, which makes those runs longer. Invariant 4 asks for
a presence key on every person event and already allows "a future presence
scheme".

## Decision

- **A new scheme, `webauthn-es256-batch`** (SPEC section 3, "Batch
  signatures"). `webauthn-es256` does not change. The signature object is
  `{"scheme", "key", "batch", "value", "authenticator", "client"}`; `batch`
  lists the ids of the events signed, sorted, without repeats, 2 to 32 of them
  (`ids.BATCH_MIN`, `ids.BATCH_MAX`), the event's own id among them.
- **Signed message** `M_B = "agatha/v0:batch:" + ",".join(batch)` (UTF-8), and
  the challenge is SHA-256(M_B) (`ids.batch_message`, `ids.batch_challenge`).
  The prefix keeps it apart from single signatures (`agatha/v0:sha256:…`) and
  wrap records (`agatha/v0:wrap:…`). Every other WebAuthn check is the same
  (`crypto.verify_webauthn_es256` picks the challenge by scheme).
- **Each event verifies alone**, with its key and the team's origins from its
  causal history, never with the other events of its batch. Step 3 checks the
  list (`batch` exactly with the batch scheme, well formed, holding the id;
  otherwise `envelope_invalid`, `models.Envelope`); step 4 the challenge
  (`webauthn_challenge`).
- **Excluded types.** A batch never signs `team.created`, `person.added`,
  `key.*` or `role.*` (`validate.batch_excluded`, `scheme_not_allowed`, checked
  with the scheme, so before parents are known). Access control stays one
  gesture per event. It is a rule of the format, not a node policy, so every
  node rejects such an event.
- **Not atomic.** A batch approves each event, not their whole: an event
  published without the rest of its batch is valid, and so is one published
  later with the same assertion.
- **Compatibility.** Ids do not change (`signature` is not in the canonical
  body), so a batch-signed log has the ids and the State of the same log signed
  event by event. Every existing event, vector and single signature stays
  byte-identical; regenerating the vectors changes no existing file.
  `PROJECTION_VERSION` is 10: the State keeps its shape, and the projection
  accepts both WebAuthn schemes when a key id is registered twice.

## Alternatives considered

- **Sign a Merkle root or a hash of the batch.** Shorter `batch`, but each
  event would then carry a proof path, and the user's authenticator would show
  nothing more. A list of at most 32 ids is small and plain.
- **A batch record outside the events** (one signed object naming the events).
  Verifying an event would need that object: every reader, the content branch
  and the GitHub Action would have to fetch it, and an event would no longer
  verify alone.
- **Reuse `webauthn-es256` with an optional `batch`.** An old verifier would
  then reject a batch-signed event with `webauthn_challenge`, the same reason
  as a forged one; a new scheme name fails as `scheme_not_allowed`, which says
  what is missing, and keeps single signatures untouched.
- **Allow every type in a batch.** Granting roles or registering keys in one
  gesture among many is where a confused deputy hurts most; those events stay
  one gesture each.
- **List the excluded types and bounds in the catalog.** Machine-readable, but
  a new catalog field for one rule; left as spec question 0033.

## Consequences

- **Release order.** A node whose core predates this scheme stores a
  batch-signed event as invalid, and invalid events are never rewritten (SPEC
  section 8): that node would keep the event invalid for good. So every node of
  a team, and the base checkout of the `agatha-gate` GitHub Action, must run
  this core before the team's first batch signature (SPEC section 3,
  "Adoption"; spec question 0034).
- This change only verifies batches. The node API, the Sign page and the
  end-to-end test come in task 2; nothing signs a batch until then.
- One gesture can now approve up to 32 events, so the page that asks for it
  must show every event it covers; that is task 2's Sign page.
