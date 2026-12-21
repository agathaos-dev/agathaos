# 0026. A decision's rule and its alternatives, what a merge gate evaluates, which CI evidence counts

- Status: Resolved
- Found in: phase 5 T7, the agatha-gate Action and agathaOS's first rules
  (decisions 0090, 0092 and 0093)
- Pinned by: `node/tests/test_mcp.py::test_a_proposed_decision_can_carry_a_rule`,
  `tests/test_github_action.py::test_plan_evaluates_against_the_merge_base`,
  `tests/test_github_action.py::test_a_pull_request_that_breaks_a_signed_rule_fails_the_check`

## Ambiguities and the reading implemented

1. **A rule is in force whatever alternative is signed.** SPEC section 8: "A
   decision's rule is in force while the decision is signed and in force".
   `decision.signed` names a `choice`, and the rule does not depend on it. A
   decision "Enforce `core` must not depend on `node`" with the alternatives
   "enforce" and "do not enforce", signed with "do not enforce", enforces the
   rule.
   - Implemented: agathaOS's rule decisions have one alternative each, and
     the runbook says to reject a rule's decision to decline it
     (`docs/dogfood/gates.md`, step 3).
   - Proposal A: a decision's rule is in force only when the signed choice is
     the recommended alternative. Simple, but it gives `recommended` a meaning
     it did not have.
   - Proposal B: `rule` moves into the alternatives. Each alternative MAY
     carry a rule, and the signed one's rule is in force. This changes the
     catalog, SPEC section 8, the vectors, the MCP tool and the Decision view.
   - Proposal C: SPEC says so explicitly, and tools propose a rule's decision
     with one alternative.
2. **What a merge gate evaluates.** SPEC does not say which commit a `merge`
   gate's evaluation names, nor what base its violations are relative to.
   - Implemented (decision 0092):
     - `commit` is the pull request's head;
     - the base is the merge base of the base branch's commit and the head.
       Only violations the pull request's own commits introduce count.
   - GitHub's merge commit is what would land, but its ref moves, so nobody
     could re-run the evaluation later. Since `gate.evaluated` does not
     record the base (spec question 0024, item 3), a re-run needs the merge
     base passed again; the job summary shows it.
   - Proposal: SPEC section 8 says a merge gate evaluates the head commit,
     and the optional `base` of 0022, item 1, records the merge base.
3. **Which CI evidence a `requires_evidence` rule reads.** This is spec
   question 0019, item 3: CI evidence is one `evidence.recorded` per workflow
   run, and the rule reads the latest, whichever workflow made it. The Action
   makes it sharper on agathaOS:
   - three workflows run on each pull request: CI, CLA and Agatha gate;
   - the Agatha gate run is ingested as `ci` evidence too, with result
     `failure` when a gate fails.

   So "green CI to close a task" would read whichever of the three finished
   last.
   - Implemented: nothing; the close gate that would use the rule is not
     configured (decision 0093).
   - Proposal: 0019's, plus an optional `workflow` in `requires_evidence`,
     matched against the evidence's `workflow` (the run's name). For
     agathaOS: `{"kind": "requires_evidence", "evidence_kind": "ci",
     "result": "success", "workflow": "CI"}`.
4. **Who evaluates a close gate.** A task is `done` only when every close gate
   has a `passed` result for it (appendix A). Nothing evaluates close gates
   when a task's pull requests merge, so configuring one reopens every done
   task.
   - Implemented: nothing; Agatha decision `sha256:bead1b8f…` asks Luis.
   - Proposal: `serve` evaluates each close gate for a task once all its
     pull requests are merged and their CI evidence is ingested, as its
     node's system actor. A gate configured later is evaluated for done tasks
     too, so they stay done when it passes.

## Resolution

Answered by Luis Fuentes on 2026-10-24. Item 1 is applied in PR #41, "Spec
answers 1: rules and gate configuration" (decision 0097):

1. **Option B.** Each alternative given as an object may carry a `rule`, and
   the signed alternative's rule is the one in force. The top-level
   `decision.proposed.data.rule` stays valid and means the same rule whatever
   the choice: agathaOS's three signed rule decisions need no new signature and
   keep their versions. A decision carries one form, never both. The MCP tool,
   the Decision view and the inbox show and take rules on alternatives. Vectors:
   `rules_on_alternatives`, `structural.json`.

Item 2 answered by Luis Fuentes on 2026-10-24 and applied in PR #42, "Spec
answers 2: gate evaluations and disputes" (decision 0100): a merge gate
evaluates the PR's head, and `base` records the merge base it was compared
with.

Item 3 answered by Luis Fuentes on 2026-10-24 and applied in PR #43, "Spec
answers 3: evidence rules and SARIF" (decision 0103), with 0019 item 3: CI
evidence records its `workflow`; by default the latest evidence of each
`(repo, workflow)` must have the result, and `requires_evidence` may name one
`workflow`. On agathaOS, f67b23b0 reads
CI, CLA and Agatha gate; `{"kind": "requires_evidence", "evidence_kind": "ci",
"result": "success", "workflow": "CI"}` reads CI only.

Item 4 answered by Luis Fuentes on 2026-10-25, Agatha decision
`sha256:bead1b8f5f5cc31217bcc02ab0ec2c903a4a23957e02e63a7dabad5cf1286fdf`
(alternative 0: configure agathaOS's close gate once a node evaluates close
gates by itself), and applied in phase 6 T7 (decision 0119) as the proposal
read:

4. `agatha serve` evaluates, after each sync, each close gate whose results its
   key sets, on every task whose PRs that count are all merged and whose CI
   runs on them are no longer open, as its node's system actor. It emits only
   when what the evaluation reads changed. A gate configured later is evaluated
   for done tasks too, so those that pass stay done. Spec 05 documents it;
   readings left open are spec question 0042.
