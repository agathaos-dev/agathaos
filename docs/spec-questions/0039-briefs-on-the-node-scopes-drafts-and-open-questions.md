# 0039. Briefs on the node: their key scopes, draft content on the branch, open questions

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:5f1993f4ddf07ac2881afa504c1f21176784f9fe41509c854b3f8a2a7aec7ffa`,
  alternative 1 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 6, briefs in the node, MCP and hook (decision 0108)
- Pinned by:
  - `node/tests/test_briefs.py::test_updates_of_a_task_and_an_initiative_and_a_rationale_use_their_scopes`;
  - `node/tests/test_briefs.py::test_a_rebuild_that_renames_the_scope_seals_the_brief_again`;
  - `core/tests/test_task_view.py::test_open_questions_are_the_open_decisions_it_implements_anchors_or_scopes`.

## Ambiguities and the reading implemented

1. **The key scope of a brief or a rationale.** SPEC section 3 says content is
   encrypted "with the key of its scope", a scope being `team` or an initiative
   id, but names no scope per kind. A `task.updated` names a task, not an
   initiative; a `decision.proposed` has a `scope`.
   - Implemented: `task.brief` in the task's initiative (for `task.updated`, the
     initiative of the task it names), `initiative.brief` in the initiative,
     `decision.rationale` in the decision's `scope`. A reader of the team scope
     reads them all.
   - Options: (a) as implemented; (b) as (a), written into SPEC section 3, and
     a reader MAY ignore content sealed with a key of another scope (wrap
     records name it); (c) every brief and rationale in the team scope, so
     that a decision's rationale is readable by whoever reads the tasks that
     implement it, whatever their initiatives.
2. **Content of unsigned drafts on the `content` branch.** A person's draft is
   sealed when it is made, and the next sync pushes its ciphertext before the
   draft is signed. A discarded draft's ciphertext stays on the branch,
   referenced by no event (the node deletes its local copy).
   - Implemented: allowed; it is unreadable without the scope key, which only
     the scope's readers hold.
   - Options: (a) as implemented; (b) SPEC section 10 lets a node drop, when it
     merges the branch, a blob that no event references after a grace period;
     (c) nodes keep draft content outside the branch until the event is signed
     (no format change).
3. **Which decisions are a task's open questions.** Nothing in the format says
   when an open decision concerns a task.
   - Implemented: `proposed` or `conflicted` decisions that the task implements,
     that carry a `task` anchor on it, or that are scoped to its initiative.
     Team-scoped proposals about the task's files are not included (an agent
     finds them with `agatha_decisions_for`).
   - Options: (a) as implemented; (b) also team-scoped proposals whose `file`
     or `symbol` anchors fall in the task's PRs or attempts; (c) only those the
     task implements or anchors, leaving the initiative's to the inbox.

## Proposed SPEC wording

- Item 1 (b), section 3, "Plaintext": "`task.brief` is sealed in the task's
  initiative, `initiative.brief` in the initiative, `decision.rationale` in the
  decision's `scope`."
- Item 2 (b), section 10: "A node MAY drop a blob that no event references
  once it is older than <period>."
- Item 3: none; it is a reading of the State, outside the format (appendix A
  could name it if other implementations show open questions).

## Proposed vectors

- Item 1 (b): `content.json` adds a rationale sealed in an initiative and read
  by a team-scope reader.
- Items 2 and 3: none.
