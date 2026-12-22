# 0007. Inbox items: when they are open, who sees them, their order

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:d6d1cea932907e69c402886344e5dfdd8c3752dde9d98ba93ca7dede282588ff`,
  alternative 0 recommended. The answer is recorded there; this file is
  frozen (see the README).
  Item 6 was closed by decision 0118.
- Found in: phase 4 (inbox API, `GET /api/t/{team}/inbox/{person}`)
- Pinned by: `core/tests/test_inbox.py`, `node/tests/test_inbox_api.py`

`docs/specs/04-decisions-inbox.md` ("Inbox") names the items, who sees them
and their order ("by severity, then age"). It does not say when an item stops
being open, how items without a severity compare with signals, or the scope of
items whose events carry none. SPEC section 6 says only that a signal goes
straight to the deciders of its scope; section 1 excludes the projection.

## Ambiguities and the conservative reading implemented

1. **Who "holds" a role for the inbox.** The roles in the State document at the
   end of the log (`roles`): a grant not followed by a revocation. A role in the
   team scope covers every scope; an initiative role covers that initiative
   (as in 0004, item 5).
2. **Scopes.** Signal: `data.scope` or `team`. Decision: its scope. Dependency
   proposal: the initiative of its `from` task (the scope `dependency.confirmed`
   is authorized in). Task proposal: its initiative. Queue proposal: `team`
   (`queue.confirmed` is authorized in `team`). Conflict:
   `decision_concurrent` the decision's scope, `role_revoked_concurrently` the
   scope of the revoked role, `queue_concurrent` and `gate_disputed` `team`.
   Rule violation: `team` (gates are configured for the team; the decision
   carrying the rule is not linked to the gate until phase 5).
3. **Recipients.** As the table: signals, decisions, dependency proposals and
   rule violations to deciders of the scope; conflicts to admins and deciders of
   the scope; queue proposals to the queue's person and team deciders; task
   proposals to devs of the initiative. The author of an item is not added (an
   agent's signal does not reach its own person unless that person is a decider).
4. **Open until.** Signal: until `signal.handled`. Decision: while `proposed`
   (a `conflicted` decision is shown as its conflict). Dependency: while
   `proposed`. Conflict: until `resolved_by`; role and gate conflicts are not
   resolved automatically (0004, item 11), so they stay open. Queue proposal:
   until a `queue.confirmed` for the same person has it in its causal history
   (a confirmation of a later proposal also closes the earlier ones it saw).
   Task proposal: until a `task.created` names it in `data.proposal` (what
   `agatha task create --from-proposal` writes). Rule violation: while the
   latest evaluation of a gate for a target has result `failed`.
5. **`task.created.data.proposal`.** Now read by the projection: it must be a
   task proposal in the event's causal history (`reference_unknown` otherwise,
   as 0004, item 6). The proposal's state becomes `accepted` and records the
   first such `task`. The task's initiative is not required to match the
   proposal's.
6. **Dismissing.** The table offers "dismiss" for dependency and task
   proposals, but the catalog has no event for it. Such proposals stay open
   until confirmed or turned into a task. Proposal: `dependency.dismissed` and
   `task.dismissed` (person, decider / dev).
7. **Severity.** Only `signal.raised` has one. Read as an integer where higher
   is more severe; every other item has severity 0. Order: severity descending,
   then age ascending (oldest first), where age is the canonical position of
   the event that opened the item (for a conflict, the later of its two
   events); ties by the item's canonical JSON. `ms` (that event's `clock.ms`)
   is returned for display only.
8. **Rule violations.** Only results equal to `failed` count; a `disputed`
   result is shown as its `gate_disputed` conflict, and other results (for
   example a scanner error) are not shown. `violations` are passed through as
   recorded: their format is defined in phase 5.
9. **Evidence attached.** Evidence whose `refs` include the item's subject (for
   a conflict, also either of its events). Anchors: the event's `data.anchors`
   (signal, decision, dependency); the decision's anchors for a
   `decision_concurrent` conflict; the PR target of a rule violation; none for
   queue and task proposals. The current location of code anchors through the
   code index is phase 5.

## Proposed SPEC wording

None in SPEC (the inbox is part of the projection). Proposed wording for
`docs/specs/04-decisions-inbox.md`: the items 2 to 9 above as an "Inbox
semantics" section, and in SPEC section 6 the two dismiss types of item 6 with
their catalog entries.

## Proposed vectors

A projection vector `inbox_recipients` with the people of
`core/tests/test_inbox.py::World` and one item of each kind, open and closed.

## Update from the spec resolutions (decision 0040, 2026-10-22)

Spec appendix A now has `pr_closed`, `sessions` and commit evidence under PR
tasks. Two readings follow from it, pinned by
`core/tests/test_inbox.py::test_rule_violations_show_their_targets_evidence_until_the_pr_closes`:

- Item 4: a rule violation whose target is a PR closed without merge is not
  open (nothing is left to block).
- Item 9: a rule violation also shows its target's evidence, which is the
  evidence on a PR target's commits, or a task target's `evidence` (which
  includes CI evidence reached through PR commits and `sessions`).

## Update from phase 5 rules and gates (decisions 0072 and 0073)

- Item 2: a rule violation now has the scope of the rules its violations name
  (`violation.rule`, a rule version): their common scope, or `team` when they
  have several or none. It goes to the deciders of each of those scopes and
  lists the versions in `rules`.
- Item 4: a `gate_disputed` conflict is now resolved by a later trusted
  evaluation (spec question 0013), and leaves the inbox then.
- Item 8: a `disputed` result still shows only as its `gate_disputed`
  conflict, which now carries the target's key; once a trusted evaluation
  resolves the dispute, a `failed` result shows as a rule violation again.
  `violations` of evidence rules have the format of SPEC appendix A ("Rules");
  the scanner's are defined with it (spec question 0019, item 5).

## Update from phase 6 queues and dismissals (decisions 0116 and 0118)

- Item 6 is closed: SPEC section 6 has `proposal.dismissed {proposal}` for task,
  dependency and queue proposals, with the authority of section 9
  ("Dismissals"). A dismissed proposal leaves the inbox; a later acceptance or
  confirmation of it still holds.
- Item 4: a queue proposal is open while no `queue.confirmed` names it, no
  dismissal names it, no later proposal of the same person has it in its
  causal history (`replaced_by`), no confirmation of the person's queue has it
  in its history, and it lists at least one task. A queue proposal item names
  its `person`.
- Items 3 and 4: the web now acts on queue proposals (reorder and confirm, or
  dismiss) and dependency proposals (confirm or dismiss), from core's
  `proposal_actions`; a queue confirmation is no longer limited to resolving a
  conflict.
