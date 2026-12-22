# 0058. Decision view: core links the supersession chain and says who may act; the node serves the rest

- Status: Accepted
- Date: 2026-10-23
- Source: Agatha session on task "Web: Decision view with alternatives and
  supersession chain"
  (`sha256:8d02c0a18755438954f3cc0c2e23e88ec5ee420de0b412b4178766657ef12319`),
  from the brief of the coordinating session; for review in its PR

## Context

`docs/specs/06-web-queues-connectors-report.md` lists a Decision view:
alternatives, chosen option, supersession chain, rule and its gate results. The
brief adds state, history, anchors, links between the steps of the chain
(predecessors and successors), and actions for deciders: sign or reject a
proposed decision, supersede a signed one, each through a person draft signed
on the Sign page (decision 0054). The browser computes no state, and any
derivation belongs in core (docs/ARCHITECTURE.md, invariant 1).

`GET /api/t/{team}/decisions/{id}` returned only core's decision document:
state, `choice`, `history` (ids of the valid transitions) and `superseded_by`.
It had no anchors, rule, times or actors of the transitions, and nothing said
which transitions a supersession follows or whether the reader may act. In
SPEC section 9 and core, `decision.superseded` names the decision it changes
(`original`) and picks one of its alternatives: the chain is the transitions of
one decision. Two concurrent signatures followed by a supersession that has
both in its history are a fork, not a line, so "the step before" is not
"the previous one in `history`".

## Decision

- **Core links the chain.** Each decision document gains `supersedes`: every
  supersession in `history` with the transitions it directly follows (the
  latest in its causal history). `projection_version` is 3, so stored
  projections are rebuilt once.
- **Core says who may act.** `agatha_core.projection.decision_actions(doc,
  decision, person)` reads a State document: `decision.signed` and
  `decision.rejected` for a proposed decision, `decision.superseded` for a
  signed or superseded one, when the person holds `decider` in the team or the
  decision's initiative (`holders`, now also what the inbox uses for its
  recipients). A rejected or a conflicted decision has none: whether a
  supersession resolves a conflict depends on the kinds of the concurrent
  transitions (spec question 0011).
- **The node serves the view** (`agatha_node.decisions`): core's document plus
  lookups that derive nothing: the proposal's actor, time, anchors and `rule`
  from the store; each transition's type, actor, time and `choice`, with
  `supersedes` and its inverse `superseded_by`; gates whose `rules` name the
  decision, with their results; `actions` for the node's person (the only one
  it drafts for); and that person's unsigned drafts acting on the decision.
- **Superseding from the web.** `POST /api/t/{team}/drafts` also takes
  `decision.superseded` (`original`, `choice`) when `decision_actions` allows
  it; one unsigned draft acts on a decision at a time, as for inbox items. The
  view offers the alternatives other than the one in force. The Sign page
  shows the decision for `original` like for `proposal`.
- **Pages and links.** The view is at `/t/{team}/decisions/{id}`, served by the
  node like `/sign`. Inbox decisions and `decision_concurrent` conflicts link
  to it. Its drafts open `/sign?draft=<short>&back=<decision path>`; the Sign
  page links back only to a decision path, rebuilt from its parts. Each step
  of the chain has an anchor (`#step-<short>`) and links to the steps it
  supersedes and that supersede it.

## Alternatives considered

- Predecessors from the order of `history` in the browser: wrong for a
  supersession that resolves concurrent transitions, and a derivation in the
  browser.
- Predecessors in the node from the stored events' `parents`: walking causal
  history is projection work, which lives only in core.
- Deciders and allowed actions in the node from the State's `roles`: the
  covering rule (a team role covers every initiative) is an authority rule;
  repeating it outside core could drift from the projection.
- `actions` for any person passed in the query: the node drafts only for its
  own person, so other persons' actions would be buttons it refuses.
- A route per action (`/decisions/{id}/supersede`): decision 0054 chose one
  draft route keyed by the event type, so `data` stays the event's.
- Showing the decision's separable content (reasoning): the State holds only
  its hash and key scope; reading content on the page is left for a later task.

## Consequences

- A web session can now draft `decision.superseded`, a high-impact type in
  spec question 0006. It still needs the person's passkey with user
  verification on the Sign page, which shows the decision and the alternative.
- The task "Supersession chain of three decisions in UI and API" can build on
  `supersedes` and the view; what "chain" should mean is spec question 0011.
- A conflicted decision cannot be acted on from its page, nor from the inbox
  yet (task "Signals and conflicts in the inbox").
