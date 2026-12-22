# 0004. Authority and computed-state readings in the projection

- Status: Resolved by the maintainer on 2026-10-22: item 2: `system` removed from `task.created`; items 1 and 3 to 11 adopted.
- Found in: phase 1 (projection)
- Pinned by: `core/tests/test_projection.py`, `spec/vectors/projection/*.json`

## Ambiguities and the conservative reading implemented

1. **Who holds roles after `team.created`.** SPEC does not say. The creator is
   added as a person and holds `admin` for the team; every other role is granted
   with `role.granted`. Only a `team.created` with empty parents counts, once
   (`team_exists`); every other event needs it in its causal history (`no_team`)
   and the same `team` value (`wrong_team`).
2. **`task.created` by `system`.** The catalog allows actor `system` but requires
   role `dev`, which only persons hold. A system `task.created` is invalid by
   authority (`role_missing`). Proposal: drop `system` from its actors, or make
   tracker imports a `task.proposed`-like type that a person confirms.
3. **"that node's key" for system events.** `key.registered` has no node field.
   A system event is valid only if its key was registered with `data.node` equal
   to `actor.node` (`key_not_owned`). Agent and person events need the key's
   `person` to be the actor's person.
4. **Node key registration.** SPEC section 4: "A node key is registered by an
   event signed with its person's presence key". Read as: only the owner, not an
   admin, registers a node key (`role_missing` otherwise). Presence keys: owner
   or admin (catalog). A key id registered twice: the later one is invalid
   (`key_exists`).
5. **Role held in causal history.** A role is held at an event if a grant is in
   its history and every revocation in its history is also in the grant's
   history (grant after revoke re-grants; concurrent grant and revoke: revoked).
   Scope `team` covers everything; an initiative scope covers that initiative,
   its tasks, its decisions and roles granted in it. `role.*` need `admin` in a
   scope covering `data.scope`.
6. **References.** Referenced entities must be in the event's causal history
   and of the right type (`reference_unknown`); this also applies to the
   optional `task` and `session` of deliveries and evidence.
7. **Strict gates and trusted evaluators.** No event registers a trusted
   evaluator. `gate.configured.data.evaluators` (key ids) lists them; a strict
   gate without it accepts no evaluation (`untrusted_evaluator`).
8. **Delivery conventions** (needed for "multi-repo task closure"): a PR is
   `(repo, ref)` with integer `ref`; it references a task through `data.task`,
   `data.session` (the session's task) or a `commit` anchor whose commit
   delivery carries `task` or `session` (the `Agatha-Session` trailer).
   `pr_merged` carries `data.merge_commit`; a `deployment` includes the commits
   in its `commit` anchors for its repo.
9. **Task state.** Precedence: cancelled > deployed > done > in_review >
   blocked > in_progress > open. `blocked` applies only to open or in-progress
   tasks. `dependency.proposed {from, to}` means `from` depends on `to`. `done`
   needs at least one PR, all merged, and every `close` gate's latest
   evaluation for the task `passed`.
10. **Decisions.** `decision.signed` and `decision.rejected` need no earlier
    transition in history (`decision_closed`); `decision.superseded` needs a
    signature or supersession and no rejection in history
    (`decision_not_signed`). `choice` is an index into `alternatives`, or an
    alternative string, or an alternative's `id` (`invalid_choice`). Concurrent
    signed/rejected/superseded on one decision are a `decision_concurrent`
    conflict (SPEC names signed and superseded; rejected is added); the
    decision is `conflicted` until a supersession that saw them.
11. **Conflict resolution.** A queue or decision conflict is `resolved_by` the
    first later confirmation or supersession with both events in its history.
    Role and gate conflicts are not resolved automatically.

## Proposed SPEC wording

Add a section "Authority" listing items 1 to 7 and 10, and an appendix
"Projection conventions" with items 8, 9 and 11 (outside the normative format,
since SPEC excludes the projection).

## Proposed vectors

`spec/vectors/projection/` already pins 2 (via unit tests), 5, 6, 8 and 10;
add vectors for 1 (second `team.created`), 3, 4 and 7.

## Resolution

Resolved by the maintainer on 2026-10-22:

- Item 2: `system` is removed from the actors of `task.created`; connectors emit
  `task.proposed` and a person confirms it. A system `task.created` is now
  invalid structurally (`actor_kind_not_allowed`), pinned by the
  `system_cannot_create_task` structural vector. Note: `task.proposed` still
  allows only `agent` actors, so a connector that signs as `system` cannot emit
  it yet; that needs its own catalog change (open question for the maintainer).
- Items 1, 3 to 7 and 10: SPEC section 9 "Authority".
- Items 8, 9 and 11: SPEC appendix A "Projection conventions".
- New projection vectors: `team_authority` (item 1), `key_ownership` (item 3),
  `node_key_registration` (item 4), `strict_gate_evaluators` (item 7). They pin
  what core already did (decision 0040).
