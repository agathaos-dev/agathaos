# 0035. The Board and the History: what a file's history lists, and how the Board orders and shows

- Status: Open in Agatha. Proposed to Luis on 2026-10-27 (phase 6 T10) as
  decision `sha256:2bfadcc4f84147db1312944cfc7c0c4db7b1e7609c5c01b6268d85c66e033fa6`,
  alternative 0 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 6 T5a, Board and History views (decision 0109)
- Pinned by:
  - `node/tests/test_board_history_api.py` (the board and history answers);
  - `web/src/BoardPage.test.tsx`, `web/src/HistoryPage.test.tsx` and
    `web/src/web.test.ts` (display, links, no control that moves a task);
  - `node/tests/test_e2e_board.py` (Chromium against a real node).

Spec 06 names the views ("tasks by computed state per initiative", "events for
a file or symbol") but not what they list in the cases below. These are the
readings the node and the web make today.

## Ambiguities and the reading implemented

1. **Which anchors a History reads.** SPEC section 7 defines anchors, and
   events carry them in `anchors` or `refs`. A `gate.evaluated` carries file
   anchors inside each violation (`data.violations[].anchors`).
   - Implemented: only top-level `anchors` and `refs`, as `GET /history` did
     before; a violation on a file is not in that file's History (the Task and
     Decision views show it).
   - Options: (a) as implemented; (b) also read violation anchors, and say so
     in spec 02.
2. **A file across commits and renames.** A `file` anchor names a path at a
   commit.
   - Implemented: the History of a file asks for `{kind, repo, path}` and lists
     every commit and line; a renamed file has two histories.
   - Options: (a) as implemented; (b) follow renames from the scanner's index
     (phase 5 T2), once it records them.
3. **What an event belongs to.** Implemented: a task when core's `task_events`
   lists the event in its timeline; a decision when the event is its proposal
   or in its `history`. A `decision.superseded` belongs to the original only,
   not to the decision named `by`.
   - Options: (a) as implemented; (b) a supersession also belongs to `by`.
4. **Initiative order on the Board.** `priority` is an integer or a label.
   - Implemented: creation order (canonical position); the priority is shown.
   - Options: (a) as implemented; (b) integers ascending, then labels, then
     creation; (c) a SPEC order for `priority`.
5. **Cancelled work on the Board.** Implemented: cancelled tasks have a column,
   and cancelled initiatives are listed and can be filtered like others.
   - Options: (a) as implemented; (b) hide them unless asked.

## Proposed SPEC wording

None: these are readings of spec 06 and spec 02, not of the event format.
Item 4 (c) would add to SPEC section 9, "Initiatives": "`priority` orders
initiatives: integers ascending, before labels in code-point order."

## Proposed vectors

None for items 1, 2, 3 and 5. Item 4 (c): a projection vector with three
initiatives of priorities `2`, `"high"` and `1`.
