# 0036. Task updates and trackers: what a connector may update

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:294fefd8b61c0b1d8ac4f9b2f8c1747eb81240daec70220fecc94840cd2020cb`,
  alternative 0 recommended. The answer is recorded there; this file is
  frozen (see the README).
  Correction to the decision's rationale: no Shortcut connector is on
  `main` yet (task 8), so proposing a story only once is a requirement on it,
  not something it already does.
- Found in: phase 6, task briefs and decision links (decision 0107)
- Pinned by: `core/tests/test_task_links.py::test_system_updates_only_the_tasks_of_its_tracked_proposals`,
  `core/tests/test_task_links.py::test_concurrent_updates_are_not_conflicts`,
  `spec/vectors/projection/tracker_task_updates.json`

## Ambiguities and the reading implemented

1. **Updates of a cancelled task, or of a task whose initiative is cancelled.**
   `task.created` needs an open initiative (`initiative_cancelled`), but nothing
   is said for `task.updated`.
   - Implemented: allowed. A title or a brief changes nothing a gate or a state
     reads, and a tracker may still edit a story after the team drops it.
   - Options: (a) as implemented; (b) `task.updated` on a cancelled task is
     invalid (`already_cancelled`), and on a task of a cancelled initiative
     (`initiative_cancelled`).
2. **Which system updates a tracked task.** Any `system` actor whose
   `task.updated` names the same tracker item as the accepted proposal, whatever
   its node or source.
   - Implemented: as stated; the item, not the node, identifies the connector's
     right.
   - Options: (a) as implemented; (b) only the node that signed the proposal
     (`actor.node` equal), so a second connector, or a stolen CI key, cannot
     edit tasks it did not propose; (c) the same `source`.
3. **One tracker item proposed twice.** Two `task.proposed` naming the same story
   are both valid, two tasks may accept them, and the connector updates both.
   - Implemented: nothing checks it; the connector (task 4) should not propose an
     item it already proposed.
   - Options: (a) as implemented; (b) a system `task.proposed` naming an item
     that an earlier proposal in its causal history names, not rejected, is
     invalid (`already_tracked`).
4. **A story that moves to another epic.** A task cannot change initiative:
   `changes` has only `title` and `implements`.
   - Implemented: a moved story keeps its task in the first initiative.
   - Options: (a) as implemented; (b) `initiative` in `changes`, person-only
     (it moves the task into another scope of roles and keys).

## Proposed SPEC wording

- Item 1 (b), section 9 "Tasks": "A `task.updated` needs the task not cancelled
  in its causal history (`already_cancelled`) and its initiative open
  (`initiative_cancelled`)."
- Item 2 (b), section 9 "Tasks": "… and is signed by the node that signed that
  proposal (`not_tracked`)."
- Item 3 (b), section 9 "Tasks": "A system's `task.proposed` naming an item that
  a proposal in its causal history names is invalid (`already_tracked`)."

## Proposed vectors

- Item 1 (b): `tracker_task_updates.json` adds an update after `task.cancelled`.
- Item 2 (b): an update by another node with the right anchor, `not_tracked`.
- Item 3 (b): a second proposal of story 123, `already_tracked`.
