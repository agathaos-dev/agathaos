# 0012. Task view: cancelling finished tasks, closed PRs, plaintext on read routes, decisions in scope

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:304ed155358da1c4ffd405ad202f19a4f476cfca45d1368e9c602dad9e28ccde`,
  alternative 0 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 4 (web Task view, decision 0060)
- Pinned by: `core/tests/test_task_view.py`, `node/tests/test_task_view_api.py`,
  `web/src/TaskPage.test.tsx`, `node/tests/test_e2e_passkey.py`

The Task view shows a task's state and why, its timeline, its PRs, evidence,
gate results, the decisions in its scope and its anchors, and lets a person
cancel it. Four points are not settled by the spec, the catalog or the
component specs.

## Ambiguities and the reading implemented

1. **Cancelling a finished task.** SPEC section 9 and core accept
   `task.cancelled` from a dev or decider of the task's initiative (or the
   team) at any time except after another cancellation (`already_cancelled`).
   The projection gives `cancelled` precedence over every state, so cancelling
   a done or deployed task hides that it was done. Implemented (most
   conservative): `task_actions` offers no cancellation of a `done`,
   `deployed` or `cancelled` task, and the node refuses that draft from the web;
   the CLI and the authority rule are unchanged.
2. **PRs closed without merge.** Spec appendix A leaves them out of
   `tasks.<id>.prs` and of the task's state. The view reads the task's PRs from
   the State, so a PR linked only through its commits disappears from the
   view once closed; one whose delivery names the task or a session of it
   stays on the timeline. Implemented: closed PRs are not listed under "Pull
   requests". Should the State keep closed PRs on the task (for example
   `tasks.<id>.closed_prs`) so the view can show them?
3. **Plaintext on the read routes.** Reads from loopback need no token (phase
   2), and spec question 0006 notes that a DNS-rebinding page can read them.
   Implemented: the task route adds decrypted session summaries only for a
   request with the API token or a web session; other readers get the
   session's `content` metadata. Should every separable content (decision
   reasoning, later) follow this rule, and should loopback reads require a
   token at all?
4. **Decisions in a task's scope.** Kept from `agatha_task_context`: the
   decisions whose scope is the team or the task's initiative, not rejected.
   Spec 03 says "decisions in force on its anchors". A team with many
   team-wide decisions lists all of them on every task. Implemented: the scope
   rule, in core (`task_decisions`), shared by MCP and the web.

## Proposed SPEC wording

- Section 9, "Tasks": "`task.cancelled` on a task that is `done` or `deployed`
  is invalid (`task_finished`)", or state that it is allowed and that the view
  asks for confirmation.
- Appendix A: "A PR closed without merge is listed in `tasks.<id>.closed_prs`
  and counts for nothing", if item 2 is wanted.
- Spec 02, HTTP API: "Separable content is returned decrypted only to requests
  with the API token or a web session."
- Spec 03 and spec 06: "Decisions in a task's scope: those whose scope covers
  the task's initiative and those whose anchors meet the anchors of the task's
  timeline", or keep the scope rule.

## Proposed vectors

- If item 1 changes: a structural or authority vector with `task.cancelled`
  after a merged PR and a passed close gate.
- If item 2 changes: `pr_closed_without_merge` extended with
  `tasks.<id>.closed_prs`.
