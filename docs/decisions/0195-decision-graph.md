# 0195. Decision graph: decisions as nodes and their points among the merges, computed in core

- Status: Accepted
- Date: 2026-11-14
- Source: Agatha task "Decision graph (1/4): decisions as nodes, their links and
  points in the merge timeline, computed in core and served by the node"
  (`sha256:b638ef94…`). On 2026-11-14 the maintainer asked for a view of a project's
  progress where decisions are nodes, from which a person can return to a decision by
  reverting the commits after it. Task 2 draws the map in the web; tasks 3 and 4
  add the return itself (Agatha decisions `sha256:2b48a131…`, `sha256:1b7ac920…`
  and `sha256:fc58f2d8…`). This record is the read model only: it changes nothing
  in the event format and writes nothing.

## Context

A return to a decision needs to know where the decision sits in the code's
history: which merge it corresponds to, and which merges came after it. The
log has every piece (decisions and their transitions, tasks and the decisions
they implement, PRs and when they merged), but nothing joins them, and every
number must come from the log (invariants 1 and 3).

## Decision

`agatha_core.decision_graph.compute(doc, events)` reads the State and the valid
events in canonical order, like `agatha_core.progress` (record 0194); it is
listed among core's pure modules (`test_purity`). `after(graph, id)` slices the
result for one decision. The node serves them at `GET
/api/t/{team}/decision-graph` and `GET /api/t/{team}/decisions/{id}/after`
behind the read access of `/progress`: on a hosted server any person signed in
to the project, observers included. The rules:

- **Nodes**: every decision in the State, in the canonical order of its
  `decision.proposed`, with the State's `state` (a `conflicted` decision shows
  as such). `proposed_at` is the clock of its proposal; `decided_at` of the last
  `decision.signed` or `decision.rejected` in its history (null while
  proposed); `superseded_at` of its last `decision.superseded` once the State
  says superseded (null while the replacement waits for its signature).
- **Alternatives** are shown as text: an alternative given as a string is
  itself, one given as an object its `title` (else its `id`). `choice` and
  `recommended` are zero-based indexes, whether the event named the alternative
  by index, by text or by `id`; `chosen` is the text of the alternative signed.
  Rules on alternatives are left to the decision view.
- **Initiatives** of a decision: those of its `implemented_by` tasks (cancelled
  ones too), in order of first appearance. `implementation` is the State's.
- **Merge time**: the `merged_at` of the PR's first valid `pr_merged` when it
  has one, else that event's clock (as the change report of record 0125 reads
  it). Order: by merge time, ties by canonical order of that observation.
- **Timeline**: every PR the State shows merged, with or without a task, in
  merge order. An entry carries the PR's tasks (all those the State names, in
  canonical order) and the decisions those tasks implement (in the order of
  their proposal). `merge_commit` is the State's, null when the merge carried
  none.
- **Merges of a decision**: the merges with a `merge_commit` of the PRs that
  count for its implementing tasks not cancelled, in merge order. A cancelled
  task's merge stays on the timeline, under the decisions its task implements,
  but does not place the decision.
- **Point**: only for a decision the State settled with a signature (`signed`,
  or `superseded` since). Its last merge; without any, the latest merge in merge
  order among those observed before its last `decision.signed` in canonical
  order. That merge may lack a `merge_commit`: it still marks where the
  decision sits. A proposed, rejected or conflicted decision has no point,
  merges or not.
- **Tasks and initiatives**: `tasks` gives the `title`, `state` and
  `initiative` of every task a decision's `implemented_by` or a timeline entry
  names, in canonical order (the web map links them by title; asked by task 2);
  `initiatives` the `title` and `state` of every initiative in the State.
- **Edges**: `supersedes` from the replacement to the original, one per
  `decision.superseded` (in canonical order, a pair once), and `shares_task`
  for two decisions one task implements (cancelled tasks too), one edge per
  pair with the ids sorted. The kinds are an open set: task 3 adds
  `returns_to` and `reverts`.
- **After a decision**: the timeline entries strictly after its point in merge
  order, newest first; those without a `merge_commit` go under `unrevertable`
  with `reason: "no_merge_commit"`. No point answers 409 with `detail` (a
  sentence) and `reason` (`not_signed` when the State has no signature in
  force, `no_merge_before` when no merge was observed before it); an id that is
  not a decision answers 404.

## Alternatives considered

- Drawing the graph in the web from the Board and decision views: a second
  projection outside core (invariant 1), with no clocks or merge times.
- Placing a decision by its signature's clock against merge times only: a
  forge's `merged_at` can precede the observation by hours, and clocks are not
  causal. The fallback reads "observed before" in canonical order, which a
  signature can see, and orders by merge time, which the code history follows.
- Giving a point to unsigned decisions with merges: a return goes back to a
  decision taken, so only signed decisions have one.
- Skipping merges without a `merge_commit` when placing a decision: the
  decision was taken after them; moving its point earlier would list them as
  merges to undo.

## Consequences

- The web map (task 2) reads one document; the return dialog (task 4) reads
  `after` to show what a return would undo, and what it cannot.
- A return (task 3) will revert the `merge_commit`s `after` lists; merges
  recorded without one stay apart until the forge delivery carries it.
- The graph grows with the log in one pass over the events next to the State,
  like the progress view.
