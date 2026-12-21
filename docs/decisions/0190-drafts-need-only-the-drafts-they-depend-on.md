# 0190. A draft has in its parents only the earlier drafts it needs

- Status: Accepted
- Date: 2026-11-03
- Source: Agatha task "Bug: an independent draft cannot be signed until every
  earlier draft is signed or discarded" (`sha256:2393b740…`), session
  `sha256:02c85f1a…`.

## Context

The node built each person draft on the store's heads plus the person's previous
unsigned draft (docs/decisions/0036, 0139). Every draft then had every earlier
one in its causal history, so drafts were signed strictly in the order they were
made: two `initiative.created` drafts that do not depend on each other blocked
each other ("Sign 9b4c4dd5 first: this draft was made after it."), the message
did not say that discarding also unblocks, and a batch had to start at the
team's first draft.

## Decision

`drafts.needs(earlier, type, data)` says whether a draft must have an earlier
unsigned draft of the same person and team in its causal history:

- its data names the earlier draft's id (a task in an unsigned initiative, the
  signature of an unsigned proposal);
- either one is an access change: `person.*`, `role.*`, `key.*`, `team.*`,
  `organization.*`, `project.*` (authority is read in an event's causal history,
  SPEC sections 8 and 9; a revoke after a register, a grant before its use);
- both change existing entities (neither is a `*.created` nor a `*.proposed`) and
  their data name a common string, such as the same task, decision or person:
  two edits of one task, or two transitions of one decision, keep their order
  instead of being left concurrent (and possibly conflicted, SPEC section 8).

A draft's parents are the store's heads not covered by the drafts it needs (and
theirs), plus those drafts. A draft that needs none is built on the heads alone:
it is signed first, in any order, and keeps its id and words, as its parents stay
in the log whatever is added after. Among concurrent events the canonical order
is by `clock.ms`, then `clock.c`, then the id (SPEC section 8): the wall time a
draft is made with is past every earlier draft of its person (`drafts._after`,
one millisecond after the last when they are made within one), so drafts made
later still come later, never in the order of their ids. Validity only asks
`clock.ms` to be at least that of each parent, which this keeps.

Discarding a draft rebuilds only the later drafts that had a dropped or rebuilt
draft among their parents or in their data; the others keep their ids. The
signing route answers 409 "sign or discard draft X first: this draft needs it".
A batch is any set of one team's drafts that holds the unsigned drafts its
members need (at most 32), signed in the order they were made; the Sign page
checks the drafts a draft needs and unchecks those that need it.

No event format change: a person event's parents were never required to be the
previous draft. Drafts already on a node keep the parents they were built with
until they are rebuilt (a discard or a passkey registration).

## Alternatives considered

- **Keep the chain and rebase at signing time** (the brief's first suggestion):
  the signed draft would get a new id, so the words the CLI printed would no
  longer match, and every later draft would be rebuilt too. Building on what a
  draft needs from the start keeps the words.
- **Only data mentions as dependencies.** Two updates of the same task, or a
  role revocation before an event that uses the role, would become concurrent;
  the order the person made them in would be lost or turned into a conflict.

## Consequences

- Two drafts that do not depend on each other (two initiatives, a rejection and a
  signal handling, two tasks of a signed initiative) are signed alone in any
  order, with the words the CLI printed, and need not share a batch.
- A batch may leave out a draft no other draft of it needs. The Sign page's
  "Sign these N together" still offers the team's selectable drafts, at most 32.
- The dependency rule is conservative: two updates that happen to name the same
  string keep their order even when they touch different things. Loosening it
  needs nothing more than a change to `drafts.needs` and its tests.
