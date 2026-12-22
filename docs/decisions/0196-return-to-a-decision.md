# 0196. Returning to a decision: a signed return decision and a task carrying the revert plan

- Status: Accepted
- Date: 2026-11-14
- Source: Agatha task "Decision graph (3/4): return to a decision in the spec,
  core and the node" (`sha256:db5cd70a…`), implementing Agatha decisions
  `sha256:2b48a131…` (a return undoes every merge after the decision's point),
  `sha256:1b7ac920…` (a person signs a return decision and a task carrying the
  revert plan; an agent opens a revert PR; history is never rewritten) and
  `sha256:fc58f2d8…` (the spec change: `returns_to` on `decision.proposed`),
  all signed by the maintainer on 2026-11-14 with alternative 0. Builds on the decision
  graph of record 0195; the web dialog is task 4.

## Context

On 2026-11-14 the maintainer asked to go back to a decision from the progress view, by
reverting the commits after it, as a destructive action. Record 0195 places a
decision among the merges (its point) and lists what came after it. The three
signed decisions settle what a return undoes, who executes it and how the log
records it; this record is how it is built.

## Decision

**Event format.** `decision.proposed` MAY carry `returns_to`, an event id
(SPEC section 6, "Returns"). By authority it names a `decision.proposed` with a
`decision.signed` of it in the event's causal history (section 9,
`reference_unknown`): the rationale of `fc58f2d8` asks for a decision that is
signed and in the causal history, and a return goes back to a decision taken.
The return's `commit` anchors name the merge commits to revert, and its `pr`
anchors their PRs. The catalog does not change: it lists the required `data`
fields of each type, and optional ones (`rule`, `implements`, `merged_at`,
`replicates`) are typed by the SPEC's prose.

**Projection** (version 17). `decisions.<id>.returns_to` on a return.
`decisions.<id>.reverted_by`, always present: the returns, in the order of
their proposal, whose `implementation` is `done` and whose `commit` anchors
name (same repo and sha) the `merge_commit` of a merged PR of a task that
implements the decision and is not cancelled. Before the revert PR merges, the
code is not reverted, so nothing is marked. A decision without tasks has no
merges of its own and is never marked, though a return may undo merges made
after it.

**Graph.** Nodes carry `returns_to` (null when none) and `reverted_by`; the
edge kinds `returns_to` (return -> the decision) and `reverts` (return -> each
decision in whose `reverted_by` it is) follow `supersedes` and `shares_task`.

**Node.** `GET /api/t/{team}/decisions/{id}/return-plan` words core's
`after(D)` as a plan: the merges with a merge commit, newest first, the
decisions and tasks they belong to, those without a merge commit apart (they
are listed, not reverted), and Markdown with one block of shell commands per
repository: a branch `agatha/return-<short id>` off the default branch, `git
revert --no-edit` per merge, `-m 1` when the commit has two parents (checked
in the checkout with `git rev-parse "$sha^2"`, since the log does not record
parents), and a push; then the PR to open, and "on a conflict, stop and raise a
signal; do not resolve it by dropping later work". Nothing with a merge commit
after the point answers 409 (`nothing_after`).

`POST /api/t/{team}/decisions/{id}/return` drafts, for the acting person, the
`decision.proposed` (subject `Return to decision <short id>: <subject>`, one
alternative, scope `team`, `returns_to`, a `commit` and a `pr` anchor per
merge, newest first), its `decision.signed` (choice 0) and a `task.created` in
the decision's first initiative, or the one given, implementing the return,
with the plan as its brief. Both later drafts name the proposal, so they have
it in their causal history; the three go to the existing batch routes as one
passkey prompt. It needs `decider` in the team (a return reverts work of every
scope) and `dev` in the initiative (403). A failure while sealing the brief
discards the drafts already made.

**Agents.** No MCP tool or agent route proposes a return (invariant 5): the
emitter refuses a `decision.proposed` with `returns_to` whatever the caller,
and the generic drafts route sends a person to the return route.

## Alternatives considered

- `returns_to` on any decision in the causal history, signed or not (the task
  brief's wording): a return to a proposal has no point to return to; the
  signed rationale asks for a signature.
- Restricting `returns_to` to person actors in the spec: an extra rule the
  signed decision did not ask for; the node keeps agents out instead.
- Listing optional data fields in the catalog for this one field: a new catalog
  convention that every other optional field would then miss.
- Reading parents from a clone to pick `-m 1` when the plan is made: the node
  may hold no clone of the code; the checkout that runs the plan knows.
- One alternative to decline the return ("keep the code"): the return is
  signed in the same prompt it is drafted with; declining is not drafting it.

## Consequences

- Task 4 adds the web dialog on these two routes: what will be undone (from
  the plan), a typed confirmation, then the batch signature.
- A return is a decision with a task like any other: its revert PR counts for
  the task through the session trailer, goes through the merge gate, and gives
  the return a point of its own on the graph.
- Merges recorded without a merge commit stay apart until the forge delivery
  carries one; the plan says so.
