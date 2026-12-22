# 0013. Conflicts in the inbox: what resolves them, who sees them, how many items

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:24a343ab5336b2d53a49bd4d694614ce7a40cd4847d132cff5c2395c5fde7055`,
  alternative 1 recommended. The answer is recorded there; this file is
  frozen (see the README).
  Items 4 (for gate disputes) and 8 were resolved on 2026-10-24, decision 0072.
- Found in: phase 4 (signals and conflicts in the inbox, decision 0062)
- Pinned by: `core/tests/test_inbox.py` (conflict and signal tests at the end),
  `node/tests/test_inbox_api.py` (conflict tests), `web/src/InboxPage.test.tsx`
  ("conflicts in the inbox"), `node/tests/test_e2e_passkey.py` (signal step)

SPEC section 8 names the conflicts, appendix A says which ones a later event
resolves, and spec 04 sends them to "Admins/deciders of scope" with the
action "Resolve with a decision". Showing each kind with the action that
resolves it left these points open.

## Ambiguities and the reading implemented

1. **What resolves a queue conflict, and with which content.** Appendix A: the
   first later `queue.confirmed` with both confirmations in its history. It
   does not say which order wins. Implemented: the web offers to keep one of
   the two confirmed orders, as a new `queue.confirmed` with that
   confirmation's `proposal` and `tasks`. Reordering, or confirming a newer
   proposal, is the "Queue proposal" action (spec question 0010).
2. **The queue's owner does not see the conflict on her queue.** Conflicts go
   to admins and deciders of the team; queue proposals also go to the queue's
   person. A dev whose queue is in conflict is not told, although she may sign
   the confirmation that resolves it (`queue_owner`). Implemented as the
   table says. Proposal: add the queue's person to the recipients of a
   `queue_concurrent` conflict.
3. **Admins see conflicts they cannot resolve.** Decision and queue conflicts
   are resolved by deciders (and the queue's owner); an admin who is not a
   decider sees them with no action. Implemented: the card says who can sign
   the resolution. Role conflicts, the admins' matter, have no resolution
   (item 4).
4. **Role and gate conflicts never close.** Appendix A: "not resolved
   automatically", and no event resolves them, so their items stay in the
   inbox for good. Implemented: the card shows the events and says that no
   action resolves the conflict yet. Proposals, each a SPEC change with
   vectors: a role conflict is resolved by a later `role.granted` or
   `role.revoked` of the same person, role and scope that has both events in
   its history (the admin restates the role); a gate dispute is resolved by a
   later evaluation of the same gate and target by a trusted evaluator (spec
   05's re-evaluation), or by a person event that acknowledges it.
5. **One item per pair.** Core adds one conflict per concurrent pair, so three
   concurrent transitions of one decision make three inbox items, which one
   supersession resolves together. Implemented as computed (the web lists
   every pair). Proposal: one conflict per subject with all its events
   (`events` already is a list), which changes the `conflicts` entries and the
   vectors.
6. **A decision conflict with a rejection.** Spec question 0011, item 3: no
   valid event resolves it. Implemented: no `resolution`, and the card and the
   Decision view say a decision cannot be superseded after a rejection.
7. **Who handles a signal.** The catalog lets a `dev` sign `signal.handled`,
   but spec 04 shows signals to deciders only, and the node drafts the action
   only for an item open in the person's inbox, so a dev can neither see nor
   handle one from the web or the CLI (core would accept a dev's
   `signal.handled` from elsewhere). Implemented as the table says. Proposal:
   either drop `dev` from the catalog roles of `signal.handled`, or show
   signals to the devs of the scope too.
8. **"A signal is raised" on a disputed evaluation.** SPEC section 8 says a
   disputed gate evaluation raises a signal, but the projection cannot emit
   events and no node component raises it yet. Implemented: the dispute is
   shown as its `gate_disputed` conflict only. Proposal: the scanner or the
   ingestion that detects the dispute raises it (phase 5).
9. **The event that used a revoked role.** A `role_revoked_concurrently`
   conflict leaves the use valid (it did not see the revocation). Spec 04
   does not say whether resolving the conflict should confirm or undo it.
   Implemented: shown, no action.

## Proposed SPEC wording

- Appendix A, "Conflicts": "A queue conflict is resolved by a confirmation
  whose `tasks` are those of one of the concurrent confirmations, or of a later
  proposal." (item 1, if the choice should be constrained.)
- Spec 04, inbox table: "Conflict | Admins/deciders of scope; for a queue
  conflict, also the queue's person | Resolve: supersede the decision, or
  confirm the queue again; role and gate conflicts have no action yet."
- Items 4 and 5 as written above, with vectors.

## Proposed vectors

- A projection vector with a queue conflict resolved by a confirmation that
  keeps one of the two orders (already covered by "concurrent queues").
- If item 4 is adopted: a role conflict resolved by a later grant, and a gate
  dispute resolved by a trusted re-evaluation.
- If item 5 is adopted: three concurrent signatures give one conflict with
  three events.

## Items 4 and 8 resolved for gate disputes (phase 5, decision 0072)

Resolved by the maintainer on 2026-10-24, in the phase 5 plan:

- **Item 4, gate disputes.** A dispute is resolved by a later evaluation of the
  same gate and target by a trusted evaluator (one of the gate's
  `evaluators`): the first, in canonical order, that has every other disputed
  evaluation in its causal history, two of them with different results. The
  re-evaluation that finds the dispute does not resolve it. Strict gates keep
  rejecting untrusted evaluators. The conflict now carries `target`, `signals`
  and, once resolved, `resolved_by`; its inbox item has no person action.
  Role conflicts are still not resolved by any event (item 4, first half, open).
- **Item 8.** The node or CI that finds an open dispute that no signal names
  raises `signal.raised` with `evaluations` (the disputed evaluations) to the
  team's deciders; `agatha_core.rules.unsignaled_disputes` lists the disputes
  that need one. The node does it in phase 5 task 5.

SPEC sections 8 and 9, appendix A ("Conflicts") and the vector
`dispute_resolved_by_trusted_evaluation` changed in the same PR. Edge readings:
`docs/spec-questions/0020-gate-disputes-and-their-signal.md`.
