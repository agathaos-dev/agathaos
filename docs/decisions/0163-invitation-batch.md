# 0163. Invitation batch: one passkey prompt adds a person with their roles

- Status: Accepted
- Date: 2026-10-31
- Source: Agatha task "P15.13b One passkey prompt to invite: batch person.added
  with role.granted of the same person" (`sha256:0eed1718…`). Implements
  decision `e8b629c5…` (alternative 1: a batch may hold exactly one
  `person.added` and the `role.granted` events of that same person, signed by
  one admin).

## Context

SPEC section 3 checks each event of a batch alone ("Not atomic", "Each event is
verified alone"). An event only sees its own `batch` list (ids) and, through its
parents, the events before it. A `person.added` cannot see the `role.granted`
events after it, and two `person.added` of one batch made concurrently cannot
see each other: no check of one event alone can reject "a batch with two
`person.added`".

## Decision

- **Catalog `batch: "invitation"`** for `person.added` and `role.granted`: a
  replica, as before, or an event of an invitation batch. `key.*` and
  `role.revoked` stay `"replicas"`.
- **The structural check (section 8, step 4) sees what parents show.** A
  `role.granted` of an invitation batch reaches the batch's `person.added`
  through parents that are events of the batch (the node's draft chain gives
  `person.added` <- `role.granted` <- `role.granted`); the events it reaches carry
  the same `signature` and are an invitation batch with it. A `person.added`
  reaches none. Otherwise `batch_shape`.
- **The projection checks the whole batch.** An invitation batch counts whole:
  each of its events is invalid by authority until every id of its batch is in
  the log (`batch_incomplete`), and invalid when together they are not one
  `person.added` and that person's roles under one assertion (`batch_shape`).
  The verdict is a function of the log alone, and it only moves from
  `batch_incomplete` to valid: the ids are fixed by the signature, so a
  complete batch never changes shape. `PROJECTION_VERSION` 16.
- **The node refuses the rest before the prompt.** `batch.plan` answers 422 when
  a batch holds a `person.added` or `role.granted` that is no replica and the
  drafts are not an invitation batch (`validate.invitation_problem`).
- **The Sign page shows an invitation group** (`batch.invitations`): a team's
  first drafts that are a `person.added` and the roles of that person right
  after it. "Approve the invitation" opens the batch review; one assertion signs
  both. Each draft can still be signed alone.

## Alternatives considered

- *Per-event checks only.* Leaves a batch of two concurrent `person.added`
  valid, against the decision's "exactly one".
- *A `person.added` that must be the batch's first id.* Self-contained, but the
  client would have to re-draft roles until their ids sort after it.
- *An atomic batch in the store* (the `person.added` pending until its roles
  arrive). The roles are pending on the `person.added` as their parent: the
  store would need a group verdict, a larger change than the projection check.

## Consequences

- An email invitation takes one Touch ID for the person and their role, then
  one for their passkey's registration (unchanged, 0161).
- A person and roles published apart (a sync between them) do not count until
  the whole batch is in the log; a view built in between shows no new person.
- Every other access event stays one passkey prompt each in the log where it is
  decided.
