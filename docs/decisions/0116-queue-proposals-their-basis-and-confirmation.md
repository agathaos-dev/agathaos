# 0116. Queue proposals: the algorithm, their basis and their confirmation

- Status: Accepted
- Date: 2026-10-26
- Source: Agatha session `sha256:cc4f935f…` on task "T6 Queues and dependencies"
  (`sha256:3ddeb8a8edb9f2f764493fcc6288c20322cc09c4f4a4ccb3dc0634883f8ce3fe`),
  phase 6 plan (Luis Fuentes approved the spec changes for queues, invariant 6);
  for review in its PR. Readings left open: spec question 0040.

## Context

Phase 6 acceptance 1: "Queue proposal is deterministic and its `basis`
recomputes the same order." Spec 06 gave the algorithm in five steps, but the
format left `basis` free (`queue.proposed` stored only `{person, tasks}`), said
nothing on how an integer and a label priority compare, and `queue.confirmed`
could list any tasks. No node emitted a proposal, and an unconfirmed proposal
stayed in the inbox for good, so a node that proposed on every change would
have filled it.

## Decision

- **Algorithm `queue/1`** (`agatha_core.queues.queue_orders`, SPEC appendix A,
  "Queues"), run by the projection on the State it computes and shown as
  `queue_orders.<person>` (absent when empty):
  - candidates: the tasks of initiatives not cancelled where the person holds
    `dev` (team or initiative) that are `open`, or `in_progress` with a session
    of the person (`actor.person`); minus the tasks of another person's
    confirmed queue. A task with an unmet confirmed dependency is `blocked`, so
    never a candidate;
  - order: in-progress first; initiative priority; the number of tasks each
    unblocks, most first; the order of `task.created`.
- **Priorities.** Integers first, ascending (1 before 2, as agathaOS uses them),
  then labels in Unicode code point order. Labels carry no meaning the format
  knows ("high" sorts before "low").
- **Dependency depth** is the number of tasks, not done, deployed or cancelled,
  that reach the task through confirmed dependencies among such tasks. It
  stays defined when dependencies form a cycle (a longest chain would not).
- **`basis`** is `{algorithm, events}`: `algorithm` names the algorithm
  (`queue/1`), and `events`, sorted and without repeats, is the log the node
  computed on (its heads, which are also the proposal's parents when the node
  emits at once). Other fields are allowed. Checked on receipt (section 8,
  step 3); every entry must be in the proposal's causal history
  (`reference_unknown`). A proposal reproduces when projecting the causal
  history of `basis.events` gives the same `queue_orders.<person>`; anyone can
  check it (`queues.recompute`, `reproduces`, `agatha queue verify`). A
  proposal that does not reproduce stays valid: reproduction is a check on the
  node, not an authority rule. An unknown algorithm is not checked.
- **`queue.confirmed`** lists exactly its proposal's tasks, in any order
  (`invalid_queue`); `tasks` of queue events have no repeats (step 3). The queue
  owner or a team decider confirms, as before.
- **State.** `queue_proposals.<id>` adds `basis`, `state` (`proposed`,
  `dismissed`, `confirmed`, with `dismissed_by`, `confirmed_by`) and
  `replaced_by`, the first later proposal of the same person that has it in its
  causal history. `PROJECTION_VERSION` 12.
- **Inbox.** A queue proposal item is open while `proposed`, not replaced, not
  seen by a confirmation of the person's queue, and listing a task; the item
  names its `person`. So a new proposal takes the place of the old one, and an
  empty proposal only clears a stale one.
- **Emission** (`agatha_node.planning.propose_queue`, run by `serve` after every
  sync and by `agatha queue propose`): a node proposes the queue of its own
  person only, when `queues.due` says the order is not that of a current
  proposal of the person (one no later proposal replaced, whatever a person did
  with it). It never proposes an order twice, so syncs that change nothing add
  nothing.

## Alternatives considered

- `basis` as a list of every event the algorithm read (tasks, roles,
  dependencies): longer, and a reader still needs their history to project
  them. The frontier says the same in a few ids.
- Labels before integers, or a fixed vocabulary (`critical`, `high`, ...): the
  format would have to define words; left to spec question 0040.
- Longest chain of dependents as the depth: undefined with cycles.
- A confirmation with a subset of the tasks, or new ones: then a person could
  take any task into their queue without a proposal; the permutation keeps the
  proposal as the one source of a queue's tasks.
- Every node proposing every person's queue: two nodes of one team would
  propose the same order concurrently, twice per change.

## Consequences

- Phase 6 acceptance 1 is pinned by the vector `queue_basis` (`reproductions`)
  and `agatha queue verify`: a proposal's basis gives its order again, though a
  task created concurrently precedes it in canonical order.
- A log written before this change keeps every event valid: agathaOS's log had
  no queue event; a stored proposal with a basis that names no events is
  invalid by authority (`reference_unknown`) rather than breaking the
  projection.
- Every change to a person's candidate tasks (a task created, started, done)
  gives a new proposal, which replaces the earlier one in the inbox; the order
  a person confirmed is not kept (spec question 0040, item 2).
