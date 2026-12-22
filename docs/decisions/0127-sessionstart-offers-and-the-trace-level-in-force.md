# 0127. SessionStart offers the next task; sessions start at the trace level in force

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha session `sha256:fcfa9a34…` on task "The future of
  agathaOS moves into Agatha" (`sha256:b0943a47…`), part 1: the gaps that the
  task 5b, task 7 and task 9 rehearsals of phase 6 acceptance criterion 5 found. The
  task's instructions set the direction (propose, do not claim; default to the
  level in force; an explicit level still wins). Readings left open: spec
  question 0046, proposed as Agatha decision `sha256:efbf95a9…`.

## Context

- **Phantom sessions.** The Claude Code SessionStart hook runs for every chat
  opened in a linked repository, not only for chats that work on a task.
  Without a current session, it started an Agatha session on the next task of
  the person's confirmed queue. On 2026-10-26 and 27 it created four phantom
  sessions on task 9: unrelated chats and the coordinating session. This session
  got one on task 8 when it opened, and had to end it by id.
- **Trace levels nobody read.** `trace_level.changed {scope, level}` has been
  in the catalog since phase 1, and core keeps `trace_levels` by scope in the
  State. But `session.start`, `agatha_start_session` and `agatha session
  start` defaulted to level 2. Criterion 5 needs a level-3 trace, which records
  each command and edited file as `step.recorded`. The session under test is
  started with only "continue task X", so nothing would ask for level 3.

## Decision

- **SessionStart offers, never claims.**
  - With a current session, the hook injects its digest as before.
  - Without one, it injects the digest of the next task of the person's queue
    (`task_context.digest(context, None)`): "No Agatha session is active for
    you. The next task of your queue is …", the brief, decisions, open
    questions and the last summary, then "If you work on this task, call
    agatha_start_session with task <id> … If this conversation is about
    something else, start no session."
  - With no queue, it lists open tasks, as before.
  - The hook never emits `session.started`.
- **The level in force.**
  - `session.level_in_force(doc, task)` reads the State: the level set for
    the task's initiative, else for the team, else 2 (`DEFAULT_TRACE_LEVEL`).
  - `session.start(..., trace_level=None)` uses it when no level is given.
    This holds for the MCP tool (`trace_level` is now optional, and its
    answer gives the level the session started at) and for the CLI
    (`--trace-level` is optional, and the CLI prints "at trace level N").
  - An explicit level wins, lower or higher.
  - A session keeps the level of its `session.started`. The PostToolUse hook
    reads it from the agent's file, as before.
- **Setting it** is a person event, drafted by `agatha trace set` (decision
  0128) and signed with the passkey.

## Alternatives considered

- **Keep claiming, but only on `source: startup`.** Resumed and cleared chats
  would stop claiming, but a new unrelated chat or a coordinator still would.
- **Claim only when the chat's first prompt names the task.** SessionStart
  runs before the prompt, so the hook cannot know.
  `UserPromptSubmit` could, but then the hook would parse free text.
- **Raise the default to 3 for everyone.** That records every command of
  every session, while the level is the scope's admins' and deciders' choice.
- **Read the level in force at each PostToolUse.** A level raised mid-session
  would apply at once, but `session.started` would no longer say the session's
  level (spec question 0046, item 2).

## Consequences

- A chat that works on a task must call `agatha_start_session` itself. Until it
  does, its commits carry no trailer. The digest says so, and `CLAUDE.md`
  says so in one line.
- The coordinating session and unrelated chats leave no sessions behind.
- A person who wants full traces of a scope signs one `trace_level.changed`.
  The criterion 5 run needs level 3 on the Phase 6 initiative:
  `agatha trace set --scope 48254ab5 --level 3`.
- An agent can still pass a lower level explicitly. Spec question 0046, item
  1, asks whether it should be refused or flagged.
