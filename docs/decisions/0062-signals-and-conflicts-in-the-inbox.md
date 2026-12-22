# 0062. Signals and conflicts in the inbox: core says what resolves a conflict and who may sign it

- Status: Accepted
- Date: 2026-10-23
- Source: Agatha session on task "Signals and conflicts in the inbox"
  (`sha256:3e39e9bcbc98da4dcd2fa8fd26cfa23d17cb5e4b1f750d4384ca954464a3bf25`),
  from the brief of the coordinating session; for review in its PR

## Context

Phase 4 accepts "Signal raised by an agent appears in the inbox of deciders
only". Spec 04's inbox table sends signals to the deciders of their scope
(action: handle with `signal.handled`) and conflicts to the admins and
deciders of their scope (action: resolve with a decision). Core already put
both in the projection's `inbox` with the right recipients (decision 0038,
spec question 0007), and the web inbox handled signals (decision 0054). What
was missing:

- A signal did not say who raised it: the State's signal document had
  severity, reason, scope and state only.
- A conflict showed its kind and two event ids. Nothing said what each event
  was, what resolves the conflict, or that some conflicts have no resolution.
  `decision_actions` offered nothing on a conflicted decision (decision 0058).

Which event resolves a conflict follows from spec section 9 and appendix A: a
later supersession or queue confirmation with both events in its causal
history resolves a decision or queue conflict; a supersession is invalid with
a rejection in its history (`decision_not_signed`), so a decision conflict
that includes a rejection cannot be resolved (spec question 0011, item 3);
role and gate conflicts are not resolved by any event. A person draft is built
on the store's heads, so a draft made after a conflict has both events in its
history. Any of this is derived state, so it belongs in core (docs/ARCHITECTURE.md,
invariant 1).

## Decision

- **Core: who raised a signal.** `signals.<id>.raised_by` keeps the actor of
  `signal.raised` (`kind`, `person`, `tool` for an agent; `node`, `source` for
  a system; `kind`, `person` for a person), as `proposed_by` does for
  decisions.
- **Core: what resolves a conflict.** Each conflict item of `inbox` adds
  `resolution`, the person event type that resolves it when signed now:
  `decision.superseded` for `decision_concurrent` when no transition of the
  decision is a rejection, `queue.confirmed` for `queue_concurrent`. It is
  absent when no event can (role and gate conflicts, a decision conflict with
  a rejection): canonical JSON has no null.
- **Core: who may sign it.** `conflict_actions(doc, item, person)` reads a
  State document: the `resolution` when `person` holds a role of that type
  (catalog roles; `decider` in the team or the item's scope) or, for a queue
  confirmation, owns the queue. `decision_actions` offers `decision.superseded`
  on a conflicted decision when `conflict_actions` does for its conflict.
  `projection_version` is 4.
- **Node: the events and the drafts.** `GET /api/t/{team}/inbox/{person}` adds
  to each conflict item `conflict_events` (each event's `id`, `type`,
  `actor`, `ms` and `data` from the store, with the titles of the tasks a
  queue lists), `actions` (`conflict_actions` for that person) and, for a
  decision conflict, the decision as `entity`. The draft route takes a
  `decision.superseded` on a conflicted decision when `decision_actions`
  allows it, and a `queue.confirmed` only when it resolves an open queue
  conflict the person may resolve; an unsigned draft shows on the conflict
  item, and one draft acts on an item at a time. Confirming a queue proposal
  from the web is still not built (spec question 0010).
- **Web.** A signal shows who raised it next to its severity, reason and
  anchors; "Mark as handled" drafts `signal.handled` as before. A conflict
  shows its kind, a sentence on what happened, its events (type, actor, time
  and what each says: the choice, the queue's tasks, the role, the result),
  then its resolution: supersede the decision with one alternative, or keep
  one of the confirmed queues. When nothing resolves it, or the person cannot
  sign what does, the card says so in plain words and offers no button. The
  Decision view offers the resolving supersession on a conflicted decision and
  says when a rejection leaves none. Strings in `en`, `es` and `pt-BR`.
- **Recipients unchanged.** Signals to deciders of their scope, conflicts to
  admins and deciders of theirs, as core computed them. Covered by core tests
  over the multi-person `World`, node tests over two nodes whose people sign
  before syncing, and the Playwright e2e (an agent raises a signal through the
  agent route; the decider handles it with the virtual authenticator; a dev's
  inbox is empty).

## Alternatives considered

- **`resolution` on the State's `conflicts` entries.** Projection vectors
  compare `conflicts` lists exactly, so a new field changes the vectors and
  the documented entry shape (`{kind, subject, events, resolved_by?}`): a spec
  change. Inbox items are not in the vectors; rejected for now.
- **Derive the resolution in the node or the browser** (from the event types
  in `conflict_events`): computes state outside core (invariant 1).
- **Node reads who raised a signal from the store.** Works, but every other
  reader of the State would have to do the same; core keeps authorship for
  decisions and task proposals already.
- **Offer `queue.confirmed` for any queue proposal from the web.** That is the
  "Queue proposal" inbox action, with reordering; out of this task's scope
  (spec question 0010).
- **Hide conflicts that no event resolves.** They would disappear from the
  only place that reports them; the card says that no action resolves them
  yet. Readings and proposals: `docs/spec-questions/0013-conflicts-in-the-inbox.md`.

## Consequences

- `projection_version` 4: stored projections rebuild once. A PR that bumps it
  in parallel takes the next number when it merges second.
- A web session can now draft `decision.superseded` on a conflicted decision
  and `queue.confirmed` on a queue conflict. Both still need the person's
  passkey with user verification on the Sign page, which shows the decision
  and choice or the queue's tasks by title.
- Role and gate conflicts stay in the inbox for good, and a decision conflict
  with a rejection too, until the spec gives them a resolution (spec
  questions 0011 and 0013).
- The node's `inbox.acts_on` and `with_drafts` take the State document, to
  map a queue confirmation to its person's queue.
