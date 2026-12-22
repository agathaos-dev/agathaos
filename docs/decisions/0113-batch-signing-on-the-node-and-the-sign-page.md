# 0113. Batch signing on the node and the Sign page

- Status: Accepted
- Date: 2026-10-26
- Source: Agatha session `sha256:64da3763…` on task "Batch signatures: node
  API, Sign page and e2e"
  (`sha256:f2c491402ba39c8cee920cb022226905324009a24dc28ed554cbba46656560e0`),
  phase 6 plan (the maintainer's choice of batch signatures, decision 0106); for
  review in its PR. It changes no event format, State document or projection,
  so no Agatha decision was proposed.

## Context

Decision 0106 put `webauthn-es256-batch` in the spec and core, but nothing
produced one. Drafts are chained: each draft's parent is the team's previous
unsigned draft (`agatha_node.drafts`), so a draft signed before its parent is
pending. One gesture can now approve up to 32 events, and the passkey prompt
shows none of them; 0106 asks the page that asks for it to show every event it
covers. Spec question 0034 (item 2) leaves "one team per batch" to the node.

## Decision

- **What a batch is** (`agatha_node.batch.plan`): the first N unsigned drafts of
  one team, in the order they were made, with N from 2 to 32 (`ids.BATCH_MIN`,
  `ids.BATCH_MAX`). They are all of the node's person, all ready, and none of a
  type a batch never signs (`validate.batch_excluded`). The request may list them
  in any order. Refusals:
  - 422 for the count, a repeated id or an excluded type;
  - 404 for an unknown id, a draft of another team, or a team not on this node;
  - 403 for another person's draft;
  - 409 for a gap, or a batch that does not start at the team's first draft
    ("sign draft X first").

  One draft keeps `webauthn-es256` and its routes.
- **Routes** (`agatha_node.passkeys`), with the same access as the single ones:
  - `POST /api/t/{team}/webauthn/sign/batch/options {drafts}` returns
    `{drafts, batch, publicKey}`: the summaries in signing order, the sorted
    ids, and request options whose challenge is `ids.batch_challenge` of the
    sorted ids (`webauthn.challenge_options`).
  - `POST /api/t/{team}/drafts/batch/signature {drafts, credential_id, client,
    authenticator, signature}` plans the batch again under the node's signing
    lock and builds the batch signature object. It submits the events in
    signing order and stops at the first invalid one, which is stored and
    flagged and stays a draft; the drafts after it are not submitted and stay
    drafts. Drafts of events stored valid or pending are removed, and the
    projection is refreshed once, at the end. It answers a result per draft
    (`valid`, `pending`, `invalid` or `not_submitted`, with reason and detail)
    with status 422 when one is invalid, else 202 when one is pending, else 201.
- **Sign page** (`web/src/App.tsx`, `web/src/batch.ts`):
  - each draft has a checkbox. Checking a draft checks the drafts of its team
    made before it; unchecking one unchecks those made after it. Checking a
    draft of another team starts a new selection;
  - a draft cannot be checked when it is not ready, when its type is excluded,
    when an earlier draft of its team cannot be checked, or past the team's
    first 32 drafts. The page says why;
  - a count line, "N drafts, one passkey prompt", and "Review and sign" open a
    review list in place of the drafts. It shows every selected draft in
    signing order: type, short id, team, every data row with the titles the
    node adds, warnings, and the draft's decrypted content when the node
    attaches it (`DraftSummary.content`);
  - before the prompt, the page computes the challenge with WebCrypto from the
    ids of the drafts it shows. If the node's challenge differs, it never calls
    `navigator.credentials.get` and says nothing was signed;
  - after signing it lists a result per draft.

## Alternatives considered

- **Any subset of a team's drafts, ordered by the node.** Drafts are chained,
  so a subset with a gap leaves its later events pending. Only a prefix of the
  chain can be valid at once.
- **Submit every event of the batch, even after an invalid one.** The events
  after it would wait as pending events whose parent may never be signed, and
  their drafts would be gone: discarding the refused draft could no longer
  rebuild them. Stopping keeps them as drafts.
- **Atomic batches: check every event in a scratch store first.** A batch is
  not atomic (0106), and the single route already stores what it receives and
  flags it. Stopping at the first invalid event keeps that behavior per event.
- **Trust the node's challenge.** The page would get a gesture over whatever
  list the node names: a node bug, or drafts rebuilt meanwhile, would sign
  events the person did not see. Recomputing it costs one SHA-256.
- **Batches across teams.** One assertion over two teams' events is valid in
  each team's log, but each team has its own origins and log, and the person
  reviews one team's work at a time. The node keeps a batch to one team.

## Consequences

- One Touch ID signs, for example, an initiative and its tasks, or the
  decisions of an inbox. Access control (`team.created`, `person.added`,
  `key.*`, `role.*`) stays one prompt per event. The node keeps no other type
  out of batches: spec question 0038.
- SPEC section 3 ("Adoption"): a team signs its first batch only once every
  node that reads its log, and the base checkout of the `agatha-gate` action,
  runs a core that verifies batches (main since decision 0106).
- The Sign page shows content only when the node attaches it to a draft; task 4
  adds content to drafts.
