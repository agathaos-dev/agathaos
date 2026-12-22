# 0037. Briefs and a decision's implementation

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:1cc5e7f68ddc7e156ebd3e75f53d87405df57671186cb1f6080e1a24daee4fff`,
  alternative 0 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 6, task briefs and decision links (decision 0107)
- Pinned by: `core/tests/test_task_links.py::test_implementation_follows_the_tasks_that_are_not_cancelled`,
  `core/tests/test_task_links.py::test_a_blocked_task_without_sessions_has_not_started`,
  `core/tests/test_task_links.py::test_brief_is_the_latest_content_of_the_task`,
  `spec/vectors/projection/task_implements.json`,
  `spec/vectors/projection/task_briefs.json`

## Ambiguities and the reading implemented

1. **A decision's implementation ignores the decision's state.** A proposed,
   rejected or superseded decision that tasks name still shows
   `implementation`.
   - Implemented: `implementation` follows the tasks only; readers show it next
     to the decision's state. A task may implement a decision before it is
     signed (the work that prepares it).
   - Options: (a) as implemented; (b) `implementation` only on a `signed`
     decision; (c) a superseded decision's tasks count toward the decision that
     replaced it (`superseded_by`), and the replaced one shows none.
2. **When a task has started.** `pending` means no task not cancelled has a
   session or a PR that counts. A blocked task with a session has started; one
   without has not.
   - Implemented: as stated (sessions and PRs, not the task state).
   - Options: (a) as implemented; (b) started = state `in_progress` or later,
     so a blocked task never counts as started.
3. **A kind that does not match its event.** The projection cannot decrypt, so a
   `task.created` whose content is a `session.summary` shows as the task's brief.
   - Implemented: readers that decrypt ignore it (SPEC section 3); the State
     cannot tell.
   - Options: (a) as implemented; (b) the node reports such content (a signal,
     or a flag in its task view) once it decrypts it.
4. **A proposal's brief before acceptance.** A connector cannot update a
   proposal, so a story edited while its proposal waits keeps the first brief
   until a person accepts the proposal and the connector sends `task.updated`.
   - Implemented: as stated (decision 0107).
   - Options: (a) as implemented; (b) a system `task.proposed` naming the same
     tracker item replaces the earlier open proposal (`replaces`), which leaves
     the inbox.

## Proposed SPEC wording

- Item 1 (b), appendix A "Tasks": "`implementation` is shown on a `signed`
  decision only."
- Item 4 (b), section 6 "Tasks": "A system `task.proposed` MAY carry
  `replaces`, an open proposal of the same tracker item."

## Proposed vectors

- Item 1 (b) or (c): `task_implements.json` adds a superseded decision.
- Item 4 (b): `tracker_task_updates.json` adds a proposal replaced before
  acceptance.
