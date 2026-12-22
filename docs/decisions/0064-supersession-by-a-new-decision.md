# 0064. A supersession names the new decision that replaces the original

- Status: Accepted
- Date: 2026-10-23
- Source: Agatha session on task "Supersession chain of three decisions in UI
  and API"
  (`sha256:c6dd011500df5e771f189b59259f31303e0142c63916f00556e221bedceec486`),
  from the maintainer's resolution of spec question 0011 (2026-10-23); for review
  in its PR

## Context

Until now `decision.superseded` carried `original` and `choice`: it switched a
decision in force to another of its own alternatives, and core kept one
decision document whose state became `superseded` while it stayed in force
(spec question 0011, items 1 and 2). Spec 04's diagram ("original superseded,
new in force") and decision 0013 ("waivers are new decisions that supersede
the original") read as a chain of decisions instead. A conflict of a signature
and a rejection could never be resolved, because a supersession was invalid
with a rejection in its history (item 3).

The maintainer resolved the question on 2026-10-23:

1. A supersession is a new decision that takes the place of the old one.
   `decision.superseded` gains `data.by`, the id of a `decision.proposed`
   whose signature takes over; the original stops being in force when `by` is
   signed. This changes the event format (SPEC, catalog and vectors in the
   same PR, invariant 6).
2. `superseded` means "replaced by another decision"; the new decision is the
   one `signed` and in force.
3. A conflict that includes a rejection is resolved by a later supersession
   that has both events in its causal history: `decision_not_signed` is lifted
   for that case.
4. The rule version is deferred to phase 5; the view keeps displaying the
   rule only.

One choice was left to this task: whether `choice` stays, for a supersession
without a new proposal, or `by` replaces it. The log of `tm_example`
holds no `decision.superseded` event, so no stored event depends on `choice`.

## Decision

- **`by` replaces `choice`.** `decision.superseded.data` is
  `{original, by}`, both required (catalog). A supersession that only switched
  the alternative would leave no new decision to be signed and in force,
  against item 2; it is now a new proposal with the same alternatives. Extra
  fields are still allowed, so an old event with `choice` and no `by` is
  structurally invalid (missing data field) and stays stored and listed.
- **Authority (SPEC section 9).** In its causal history a supersession needs a
  signature or a supersession of the original, every rejection there
  concurrent with one of them (`decision_not_signed`); the original not
  superseded already, that is, its latest transition not a supersession whose
  `by` is signed there (`decision_closed`: the replacement is superseded
  instead, so a chain stays a line); and `by` a decision in its history
  (`reference_unknown`), not the original, with no rejection and no
  supersession of its own there (`invalid_by`). A new reason code,
  `invalid_by`.
- **States (SPEC appendix A).** The last transition decides, as before.
  After a supersession the original is `superseded` once `by` has a signature
  anywhere in the log (`superseded_by` names `by`, no longer the event), and
  `signed`, still in force, until then (`pending_by` names `by` while it is a
  proposal; a rejected `by` never takes over, so it is no longer linked).
  `choice` is the choice of the last signature. A supersession whose replacement is not
  signed may be followed by another one that names a different decision.
  Each decision lists the decisions it replaces (`replaces`), in the order of
  their supersessions. `supersedes` (transition links, decision 0058) is
  unchanged. `projection_version` is 5.
- **Conflicts.** A decision conflict is resolved, as before, by the first later
  supersession with both events in its history; it can now include a
  rejection. The inbox's `resolution` is `decision.superseded` unless the
  decision has no signature or a rejection concurrent with none (two
  rejections).
- **Core reads the chain.** `decision_chain(doc, id)`: the decisions linked
  to one by supersessions, oldest first (predecessors through `replaces`, then
  successors through `superseded_by` or `pending_by`), each once.
  `replacement_candidates(doc, id)`: decisions that may be `by` now, open
  proposals or decisions signed once and still in force, outside the chain.
  `decision_actions` offers nothing on a superseded decision.
- **Node.** The Decision view adds `chain` (core's documents of the chain),
  `replacements` (candidates of the same scope, oldest proposal first, when
  the person may supersede) and, on each supersession step, `by` with its
  subject. The draft route takes a person `decision.proposed` (it acts on no
  item; the catalog requires no role) and a `decision.superseded` whose `by`
  is a candidate or the person's unsigned proposal draft. The Sign page shows
  that proposal's subject next to `by`. New CLI command `agatha decision
  supersede ORIGINAL --by DECISION`, or `--subject` and `--alternative` to
  draft the person's proposal first; both use the node's checks.
- **Web.** The Decision view shows the chain, each decision linked, the one in
  force marked, and says when a decision stays in force until its replacement
  is signed or what a proposal replaces once signed. A decider supersedes a
  decision with a new decision (a form prefilled with its subject and
  alternatives: two drafts, then the Sign page leads to the new decision) or
  with a decision already proposed (one draft). The inbox sends a decision
  conflict to the decision's page. Strings in `en`, `es` and `pt-BR`.
- **Agents propose, people supersede (invariant 5).** No MCP tool emits
  `decision.superseded`; `agatha_propose_decision` now says that a person
  supersedes the old decision with the proposal.

## Alternatives considered

- **Keep `choice` as an optional alternative to `by`.** Cheaper for "switch to
  the other alternative" (one draft instead of three), but one event type
  would mean two things, and a decision `superseded` while still in force
  contradicts item 2. Rejected; recorded as a discarded attempt on the task.
- **The supersession signs the new decision** (`by` plus its `choice` in the
  same event). One passkey prompt fewer, but the maintainer's resolution makes the
  original stop being in force when `by` is signed, and `decision.signed`
  would no longer be the only event that puts a decision in force.
- **The original is superseded as soon as the supersession is signed.**
  Simpler state, but nothing would be in force between the supersession and
  the new decision's signature, and a rejected replacement would leave none.
- **A new state for a pending supersession** (`superseding`). Every reader of
  `signed` as "in force" would need to learn it; `signed` with `pending_by`
  says the same.
- **`superseded_by` keeps naming the supersession event.** The event is in
  `history`; a chain of decisions links decisions.
- **Allow superseding a superseded decision again** (A by B, then A by C).
  Two decisions would claim to replace A while B stays in force; superseding
  B keeps the chain a line. Concurrent supersessions remain possible and are a
  conflict, resolved by a later supersession.
- **Require `by` in the original's scope.** Not in the maintainer's resolution; the web
  offers only same-scope candidates, the event format allows any.
- **One route that makes both drafts** (`/decisions/{id}/supersede`).
  Decision 0054 keeps one draft route keyed by the event type; the web makes
  the two drafts in order and the Sign page signs them in order.
- **Chain and candidates computed in the node or the browser.** Walking links
  and deciding which decision may be `by` are projection rules (invariant 1).

## Consequences

- Event format change: SPEC sections 5, 9, 11 and appendix A, the catalog
  (`core/src/agatha_core/catalog.json` byte-identical), and the vectors
  `superseded_decision` (regenerated), `supersession_chain` and
  `rejection_conflict_superseded` (new).
- `projection_version` 5: stored projections rebuild once.
- Replacing a decision from the web takes three passkey prompts: the
  proposal, the supersession and, on the new decision's page, its signature.
  From an agent's proposal it takes two.
- Edge readings left open (concurrent supersessions of each other, two
  concurrent rejections, the replacement's own conflicts):
  `docs/spec-questions/0014-supersession-chain-edges.md`.
