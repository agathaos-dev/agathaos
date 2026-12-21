# 0043. Briefs in the web: updates of finished tasks, which decisions a task may implement, provenance without a token

- Status: Resolved (see "Resolution")
- Found in: phase 6 T5b, briefs, rationale and implementation in the web (decision 0121)
- Pinned by:
  - `core/tests/test_task_view.py::test_devs_and_deciders_of_its_scope_may_update_a_task_and_cancel_it_not_finished`;
  - `node/tests/test_web_briefs.py::test_the_task_view_shows_the_brief_decisions_questions_and_dependencies`;
  - `node/tests/test_web_briefs.py::test_what_the_page_cannot_draft`;
  - `web/src/TaskPage.test.tsx` ("drafts an update of the title, the decisions and the brief").

## Ambiguities and the reading implemented

1. **Updating a finished task.** SPEC section 9 accepts `task.updated` from a
   `dev` or `decider` of the task's initiative in any state; spec question 0012
   made the web offer no cancellation of a `done`, `deployed` or `cancelled`
   task, because it would hide that state.
   - Implemented: core's `task_actions` offers `task.updated` in every state;
     an update changes a title, links or a brief, not the state.
   - Options: (a) as implemented; (b) offer it only before `done`, like
     cancellation, and let the CLI correct finished tasks; (c) offer it on a
     finished task with a confirmation that says the task is closed.
2. **Which decisions the web lets a task implement.** SPEC section 9 accepts
   any `decision.proposed` in the update's causal history, whatever its scope
   or state (a rejected one too). The CLI takes any of them.
   - Implemented: the form lists the decisions the task implements and those in
     its scope (core's `task_decisions`: team or its initiative, not rejected);
     the node refuses an id that is not a decision of the log.
   - Options: (a) as implemented; (b) any decision of the log, searched by
     subject; (c) as (a), and core refuses `implements` naming a rejected
     decision (`implements_rejected`).
3. **Provenance of a brief without a token.** Plaintext goes only to a caller
   with the API token or a web session (spec question 0012, item 3). The event
   that carried a brief, its author and time are in the log, which loopback
   reads already return.
   - Implemented: such a caller gets `{state: "unavailable", reason:
     "no_access", event, by, ms}`.
   - Options: (a) as implemented; (b) `{state: "none"}`-like silence, which
     hides that a brief exists; (c) require a token for every loopback read
     (spec question 0006).

## Proposed SPEC wording

- Item 1 (b): spec 06, Task view: "The view offers `task.updated` only for a
  task not finished."
- Item 2 (c): section 9, "Tasks": "`implements` naming a rejected decision is
  invalid (`implements_rejected`)."
- Item 3: spec 02, HTTP API: "A read without the API token or a web session
  gets a separable content's provenance, not its text."

## Proposed vectors

- Item 2 (c): an authority vector with `task.updated` whose `implements` names
  a rejected decision.
- Items 1 and 3: none (readings of the node and the web).

## Resolution

Luis Fuentes answered on 2026-10-26 with Agatha decision
`sha256:27239d4f80269bbf41424720ec9c7080e28e2c155f96b057272e9a2a0cba38a3`,
alternative 0, "Keep the readings implemented" (items 1 a, 2 a and 3 a). The
readings were built in phase 6 T5b, PR #50 (decision 0121), so nothing changes
in the code. Spec 02 ("Plaintext") already says what a read without a token
gets.
