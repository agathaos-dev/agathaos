# 0198. Decision lineage: areas and what led to each decision, from file anchors, in core

- Status: Accepted
- Date: 2026-11-15
- Source: Agatha task "Decision graph (5/6): areas and lineage in core — what
  led to each decision and the path to the present" (`sha256:7ac76e65…`),
  implementing Agatha decision `sha256:22aa7fc0…` ("How the Decisions map
  separates decisions and shows what led to each one"), signed with
  alternative 0. Task 6/6 redraws the Decisions map on this data. No change to
  the event format: everything is read from anchors the log already holds.

## Context

The maintainer reviewed the Decisions map of record 0195 on tm_example (2026-11-15).
Its lanes are initiatives, reached through implementing tasks, and 78 of 96
decisions have no task, so they share one "Team (no task)" lane. Its only
decision-to-decision edges are 7 `supersedes` and 21 `shares_task`, and nothing
says which decisions led to the present. File anchors are the one relation most
decisions carry: 92 of 96 decisions anchor files (298 file anchors).

## Decision

`agatha_core.decision_graph.compute` adds areas and lineage to the graph of
record 0195, from the `file` anchors of each `decision.proposed`; `led_to(graph,
id)` sits beside `after`. Both stay pure (`test_purity`): only the State and the
valid events in canonical order.

- **Files**: a node's `files` are the `path`s of its proposal's `file` anchors,
  in anchor order, each once (the anchor's `repo` and `commit` are not read).
- **Common files**: files anchored by more than a third of the decisions that
  anchor any file. On tm_example that is `spec/SPEC.md` alone (46 of 93; next
  is `docs/specs/07-hosted.md`, 22).
- **Area**: the top-level directory holding most of a decision's counted files;
  `"(root)"` for a file at the repository root; a tie goes to the directory of
  its first counted file; `"other"` without a file anchor. When every file of a
  decision is common, they all count. Otherwise only its files that are not
  common count, and of those, **Markdown files (`*.md`) count only when the
  decision anchors no other non-common file**. `areas` lists `{id, decisions}`,
  ordered by each area's first decision (the order of the map's columns).
- **`builds_on`** edges, later -> earlier, with the `files` they share: for each
  non-common file of decision D, D builds on the latest decision proposed
  before D in canonical order that anchors the file and was signed (superseded
  since or not). A proposed or rejected D builds on what it would change; a
  proposed, rejected or conflicted decision is nobody's base. The edges from D
  to one decision merge into one, files in D's anchor order, targets in
  canonical order. One chain per file, not a clique: each decision links to the
  latest one before it only. Markdown counts here: a spec shared by two
  decisions is lineage, even when it does not place them.
- **Edge order**: `supersedes`, `builds_on`, `shares_task`, `returns_to`,
  `reverts`.
- **In force**: `in_force` is true when the State says `signed` (so not
  superseded) and `reverted_by` is empty; `present` lists those ids in
  canonical order. `on_path` marks the path to the present: the decisions in
  force and their ancestors through `supersedes` and `builds_on`.
- **Led to**: the ancestors of a decision through `supersedes` and
  `builds_on`, nearest first (fewest edges, then the latest proposal first),
  each as `{id, subject, via}`; `via` lists the edges that reach it from the
  decision or its other ancestors, nearest first, as `{from, kind, files}`
  (`files` empty for `supersedes`). `shares_task`, `returns_to` and `reverts`
  are not lineage.
- **Node**: `GET /api/t/{team}/decision-graph` carries the new fields; `GET
  /api/t/{team}/decisions/{id}/led-to` answers `{decision, led_to}`, 404 for an
  id that is not a decision, behind the graph's read access.

### The Markdown refinement

The brief counted every non-common file toward the area. Measured on
tm_example, that put 59 of 96 decisions in `docs`: most decisions anchor the
spec in `docs/specs/` beside the code it describes, and the acceptance asked
that no area hold more than half. Counting Markdown only when nothing else
places the decision gives the areas below. The coordinating session made this
refinement when it measured the rule; it changes only `area`, not lineage.

## On tm_example (2026-11-15, 3631 events, 97 decisions)

Recorded from a read-only backup of the node's database
(`sqlite3 -readonly agatha.db ".backup copy.db"`), with `compute` from this
branch:

```
events 3631  decisions 97  with file anchors 93
common files: ['spec/SPEC.md']
areas (first decision order):
  core         9   9.3%
  docs        35  36.1%
  node        24  24.7%
  scanner      2   2.1%
  other        4   4.1%
  .github      1   1.0%
  spec        10  10.3%
  (root)       3   3.1%
  server       2   2.1%
  web          7   7.2%
largest area: 35 of 97 -> more than half: False
edges by kind: {'supersedes': 7, 'builds_on': 94, 'shares_task': 21}
builds_on edges 94 touching 77 decisions
decisions with a builds_on or supersedes edge: 77 of 97 (>= 60: True)
in force (present): 89; on the path to the present: 96
longest led_to: 50 ancestors, 1b7ac920 Who executes a return to a decision and how it reaches the code
```

## Alternatives considered

- Counting Markdown like any other file (the brief as written): 59 of 96
  decisions in `docs`.
- Area by majority over all files, common ones included: `spec` absorbs every
  decision that anchors `spec/SPEC.md` beside its own code.
- Linking every pair of decisions that share a file: a clique per file, which
  draws nothing readable and says nothing about order.
- Building on the latest earlier decision whatever its state: a rejected or
  never-signed proposal is not what the project stands on.
- An explicit `builds_on` list on `decision.proposed` (alternative 2 of the
  decision): a spec change, and the 96 decisions already in the log would have
  no lineage.

## Consequences

- The web draws columns by `areas`, `builds_on` edges with their files, the
  path to the present with `on_path`, and "What led to it" with `/led-to`; it
  derives none of it (invariant 1).
- On tm_example 89 of 97 decisions are in force and 96 are on the path to the
  present: most signed decisions stay in force, so the path dims little. The
  path narrows as decisions get superseded or reverted.
- In a small log any file shared by two decisions is common (with fewer than
  six decisions anchoring files, two of them are more than a third), so lineage
  shows once a team has a few decisions.
- A file moved or renamed breaks the chain at the move: anchors name paths, not
  history.
