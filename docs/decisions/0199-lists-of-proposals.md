# 0199. Lists of proposals: confirm or dismiss many dependencies with one prompt

- Status: Accepted
- Date: 2026-11-16
- Source: Agatha decision `sha256:e0e7a851…` ("Confirming or dismissing many
  dependency proposals at once"), signed by the maintainer with alternative 0
  (list events, the inbox folded per initiative and proposer, a CLI that takes
  several ids, `--initiative` or `--all`); Agatha task proposal
  `sha256:cace1d8e…`. A change of the event format: `spec/SPEC.md`, the catalog
  and the vectors change with it (docs/ARCHITECTURE.md, invariant 6).

## Context

An agent proposed 1,210 dependencies on `tm_lab_data` (org `org_lab`): F1a
438, F0 276, F1b 240, F2 186, F3 70, all `p_example` / `claude-code`, origin
`declared`. Each confirmation was one person event naming one `proposal`, and a
batch signature covers at most 32 events (`ids.BATCH_MAX`, record 0106):
⌈1,210 / 32⌉ = 38 passkey prompts. Each open proposal was its own inbox item:
the maintainer's inbox showed 1,249 items. Raising `BATCH_MAX` is quadratic, since every
event of a batch carries the whole id list (1,210 events of 1,210 ids is about
108 MB of signatures).

## Decision

- **Format** (SPEC section 6, "Lists of proposals"). `dependency.confirmed` and
  `proposal.dismissed` carry exactly one of `proposal` or `proposals`: event
  ids, sorted, without repeats, 2 to 256 of them (`ids.PROPOSALS_MIN`,
  `ids.PROPOSALS_MAX`). The catalog says so with a new per-type key, `one_of`
  (`[["proposal", "proposals"]]`), and neither type requires `proposal` any
  more. Step 3 reports a group with no field as its first field missing (`data
  missing proposal`) and two fields as `data invalid: proposal: only one of
  proposal, proposals`; `models.proposals_problem` types the list.
- **Authority** (SPEC section 9). A list acts on each proposal as an event
  naming it alone would, and on all of them or none: the projection checks every
  id in the order listed (reference, role, open) before it changes any, and the
  first that fails gives the reason. A dismissal may list task, dependency and
  queue proposals together, each checked with its own kind's role. The
  `confirmed_by` or `dismissed_by` of each is the list's id.
- **Inbox** (core, `PROJECTION_VERSION` 18). The open dependency proposals of
  one initiative (of their `from` task) and one proposer fold into one
  `dependency_proposals` item: the first's subject and age, `proposals` in
  canonical order and `proposed_by`. One alone stays a `dependency_proposal`.
  `proposals.list_actions` is what a person may sign on every proposal of a list.
- **Node.** The drafts route accepts lists when core says the person may sign on
  each (409 naming the first that fails) and no unsigned draft of theirs acts on
  any; a group item shows the drafts acting on any of its proposals. A list
  draft's context adds `listed` (each proposal with its tasks and titles).
  `agatha dependency confirm|dismiss` take several ids, `--initiative` or
  `--all`, with `--proposed-by` (an agent tool, person or node), and draft one
  event per initiative and per 256 of its dependencies (`inbox.list_data`).
- **Web.** The group card says "Confirm N dependencies proposed in I", with
  "Confirm all N" and "Dismiss all N"; its details list each dependency with a
  box to pick some. Each action plans the lists (`dependencyLists.listData`),
  previewed as one sentence. The Sign page explains a list ("Confirms N proposed
  dependencies…") and lists every dependency it names.

## Verified on a copy of `tm_lab_data`

On a copy of the node's home (no signature made, nothing synced), with this
branch:

```
$ agatha dependency confirm --all --team tm_lab_data --port 1
1210 dependencies in 7 drafts, one passkey prompt
draft a0b10bad  dependency.confirmed  256 proposals
draft dd183492  dependency.confirmed  20 proposals
draft 898ee507  dependency.confirmed  256 proposals
draft 15bd972e  dependency.confirmed  182 proposals
draft df1e60ab  dependency.confirmed  240 proposals
draft 9fbae985  dependency.confirmed  186 proposals
draft b898a5f9  dependency.confirmed  70 proposals
```

`agatha_node.batch.plan` takes the 7 drafts as one batch (one assertion). The
log as it is, before any confirmation, projects to 44 inbox items instead of
1,249: 5 `dependency_proposals`, 38 decisions and 1 queue proposal.

## Alternatives considered

The decision's other alternatives: one event per initiative confirming every
open proposal of its causal history (the set confirmed would be implicit, and
one dependency could only be left out by dismissing it first); raising
`BATCH_MAX` (quadratic growth of the log); a Merkle batch scheme (general, but a
new signature scheme, and still 1,210 events and drafts); folding the inbox only
(38 prompts left).

Within alternative 0:

- **Skip ids already confirmed instead of all or nothing.** An event would then
  mean less than it lists, and two readers of a list would have to agree on
  which ids it skipped. With all or nothing, a list concurrent with another
  confirmation fails whole and the node drafts the rest again.
- **Keep `proposal` required and add an optional `proposals`.** Two fields
  naming the same thing on every list event; `one_of` says what an event carries
  in the catalog, where machines read it.
- **Lists per proposer and initiative only.** The CLI and the inbox group by
  initiative because authority is checked per initiative; a list may still name
  dependencies of several initiatives, each checked with its own scope.

## Consequences

- **Adoption** (SPEC section 3). A core that does not know `proposals` finds a
  list event invalid (it lacks `proposal`) and never rewrites it: every node that
  reads a team's log, and the base checkout of `agatha-gate`, must run this core
  before the team's first list.
- Existing events and vectors are unchanged; `structural.json` gains the list
  cases and `projection/proposal_lists.json` is new. The State's shape changes
  only in the inbox; `test_performance`'s digests are main's State with that
  folding and version 18, checked equal to this projection's output.
- Accepting many task proposals (`task.created`) is still one event each.
