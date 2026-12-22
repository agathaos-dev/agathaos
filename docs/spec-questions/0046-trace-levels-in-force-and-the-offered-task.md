# 0046. Trace levels in force and the task SessionStart offers: readings left open

- Status: Resolved (see "Resolution")
- Found in: phase 6, part 1 (decisions 0127 and 0128), from the rehearsals
  of acceptance criterion 5
- Proposed to the maintainer in Agatha (2026-10-27): decision
  `sha256:efbf95a9a84149eb282e0c059d9cd002be69307b65b12ff8e1d48a73680aa835`,
  alternative 0 recommended (the readings implemented), one
  alternative per other option below.
- Pinned by:
  - `node/tests/test_trace_levels.py`;
  - `node/tests/test_task_context.py::test_session_start_proposes_the_next_queued_task_and_starts_nothing`.

SPEC section 6 lists `trace_level.changed {scope, level}` among the governance
types, the catalog requires admin or decider in its scope, and core keeps
`trace_levels` by scope in the State. Nothing says
what the level in force for a task is, or what a session does with it. Until
this change no code read it: every session started at level 2 unless its
starter asked for another. Decision 0127 makes a session started without a
level start at the level in force for its task. Some choices could go another
way.

## Ambiguities and the reading implemented

1. **An explicit level below the one in force.**
   - Implemented: an explicit `trace_level` (MCP), `--trace-level` (CLI) or
     argument always wins, lower or higher. The task 10 brief asked for it.
   - Options:
     - (a) as implemented;
     - (b) the node refuses an agent's level below the one in force (the MCP
       tool fails with the reason); a person's terminal may still lower it;
     - (c) core flags a `session.started` whose level is below the one in
       force at its place in canonical order (SPEC sections 6 and 9, and
       vectors): the session stays, and the inbox shows it.
2. **A level changed while sessions run.**
   - Implemented: a session keeps the level its `session.started` carries.
     Raising the level to 3 records steps only for sessions started after it.
   - Options:
     - (a) as implemented;
     - (b) the PostToolUse hook reads the level in force at each call, so a
       raised level records steps of running sessions from then on, and their
       `session.started` no longer says the level of every step.
3. **Which scope wins.**
   - Implemented: the most specific. The task's initiative's level, if one
     was set, else the team's, else 2. A later team change does not override
     an initiative's level.
   - Options:
     - (a) as implemented;
     - (b) the latest `trace_level.changed` in canonical order among the team
       and the task's initiative.
4. **The task SessionStart offers.**
   - Implemented: the first task of the person's confirmed queue that is open
     or in progress, even when another agent session of the person is already
     started on it. The digest shows its state and the last session summary.
   - Options:
     - (a) as implemented;
     - (b) skip tasks with a started session of the person (the coordinating
       session is then offered the next free task);
     - (c) offer the first three tasks of the queue, each with its title and
       state, and the digest of the first only.

## Proposed SPEC wording

For item 3, informative, in section 6 after the list of groups:

> The trace level in force for a task is the level of the latest valid
> `trace_level.changed` for the task's initiative, else for the team, else 2.
> A `session.started` records the level the session runs at; it MAY differ
> from the level in force.

No vectors: the projection already computes `trace_levels` per scope, and the
level in force is read by the node.

## Proposed vectors

None for the readings implemented. Option 1 (c) needs authority vectors.

## Resolution

The maintainer answered on 2026-10-27 with Agatha decision
`sha256:efbf95a9a84149eb282e0c059d9cd002be69307b65b12ff8e1d48a73680aa835`,
alternative 0, "Keep the readings implemented" (items 1 a, 2 a, 3 a and 4 a).
The readings were built in phase 6 part 1, PR #53 (decisions 0127 and
0128), so nothing changes in the code. Spec 03 states the level in force. The
informative sentence proposed above for SPEC section 6 is not in SPEC yet: the
next change to that section can add it.
