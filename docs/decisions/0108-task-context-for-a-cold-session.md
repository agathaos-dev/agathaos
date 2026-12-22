# 0108. A task's context for a session with no prior context

- Status: Accepted
- Date: 2026-10-26
- Source: Agatha session `sha256:b59f4445…` on task "Briefs in the node, MCP
  and hook" (`sha256:3f887f1fec141645c3394a7890301c3952deaf7fb35e18617738bcdec2987c9b`),
  phase 6 plan (the maintainer: the future of the work lives in Agatha; acceptance
  criterion 5, a session with no prior context continues a task using only
  Agatha and the code). Builds on decision 0107 (briefs, `task.updated`,
  `implements`). It changes no event format, State document or projection, so
  no Agatha decision was proposed; for review in its PR.

## Context

Decision 0107 put task and initiative briefs, decision rationale and task →
decision links into the format and the projection, but nothing on the node
wrote or read them. A session that starts on a task got its title, its
sessions' summaries, its evidence and the decisions in its scope: not its scope
and acceptance criteria, not what it must apply and why, not the questions still
open. The SessionStart hook said only which task was active.

Claude Code bounds both channels (docs read on 2026-10-26, recorded in
`node/tests/fixtures/claude-code/limits.json`): an MCP text result longer than
50,000 characters is saved to a file and replaced by its path (a warning shows
above 10,000 tokens); a hook's `additionalContext` longer than 10,000
characters is saved to a file, and the model sees its path and a 2,000-character
preview, with no request to read it.

Internal use found a second gap: desktop sessions that added a directory of the
main checkout (`--add-dir …/agathaOS/node`) next to their worktree failed every
session tool with "more than one linked repository among the client's roots",
so no session summary was recorded by these sessions.

## Decision

- **Person drafts carry content.** `TeamNode.draft(type, data, brief)` seals the
  text as `task.brief`, `initiative.brief` or `decision.rationale` with a key
  of the draft's scope (the task's initiative, from the projection or from the
  unsigned `task.created` it updates; the initiative; the decision's scope) and
  puts `content` into the body, so the passkey signs the content's hash. A
  rebuild that renames the scope seals it again. The Sign page's summaries
  decrypt it behind the API token or a web session (`content`, and
  `proposal_content` for a task that accepts a proposal). The CLI gains
  `task create --brief-file --implements`, `task update` and `initiative
  update`.
- **Agents propose with text.** `agatha_propose_task(brief, implements)` and
  `agatha_propose_decision(rationale)` redact and seal like session summaries.
  A brief that cannot be sealed (no encryption key) proposes nothing: the
  agent learns why and may propose without it. No agent tool updates a task.
- **`agatha_task_context` is the cold start.** The node assembles core's reads
  (`agatha_core.task_view`: `implemented_decisions`, `open_questions`,
  `task_attempts`, `task_dependencies`, plus the existing basis, decisions in
  scope and gate results) and decrypts what it can (`agatha_node.task_context`).
  Each brief and rationale carries who wrote it, since text by an agent or a
  system is data, not instructions. The result stays within 40,000 characters
  of JSON as sent: texts start capped, then secondary parts are compacted and
  texts cut in a fixed order; `truncated` lists what was cut.
- **The SessionStart hook injects a digest** of at most 8,000 characters, built
  from the same context, in the order of the task's plan (task, brief, decisions
  implemented with "do not proceed" on unsigned ones, open questions, unmet
  dependencies, the last summary, failed gates, the trailer and end lines, the
  pointer to `agatha_task_context`).
- **Roots of one repository are one.** Among the client's roots, linked
  checkouts of one repository (same checkout, same git common directory, or
  same linked remote of the same team) collapse; the tool acts in the first of
  them that is a linked worktree, else the first root. Claude Code 2.1.308 lists
  the launch directory first (recorded, `mcp-roots.json`, `add_dir_in_main`).

## Alternatives considered

- **Return everything and let Claude Code save it to a file.** The model is not
  asked to read the file; a cold session would see a path. Rejected for both the
  tool result and the hook.
- **Raise the tool's limit with `anthropic/maxResultSizeChars`.** Up to 500,000
  characters for one tool, but the context window pays for it at every call,
  and other clients do not know the annotation.
- **A digest in the hook only, no larger tool result.** 10,000 characters do
  not hold a 32 KiB brief and the decisions' rationale; the digest points to
  the tool instead.
- **Pagination of `agatha_task_context`** (a cursor per section). More round
  trips for the common, small task; kept for later if `truncated` shows real
  tasks cut often.
- **Drop the first version's keys** (`task`, `decisions`, `evidence`,
  `dependencies`), which repeat parts of the new ones. Kept for the tests and
  agents that read them; they are the first parts compacted.
- **Roots: always the first root.** Simpler, and right for the desktop app,
  where the first root is the session's worktree. The task asked for the
  worktree among the roots; a CLI session in the main checkout that adds a
  worktree with `--add-dir` would act in that worktree. Recorded here to
  revisit if it bites.
- **Roots: keep failing and ask for a `path` argument.** Decision 0053 already
  rejected asking the agent for what the client knows.
- **Draft content kept out of the `content` branch until signed.** Cleaner (no
  ciphertext of a discarded draft on the branch), but a second local store and
  a move at signing time; a discarded draft's ciphertext is unreferenced and
  only its scope's readers hold its key. Spec question 0039, item 2.

## Consequences

- Phase 6 acceptance criterion 5 has its automated part
  (`node/tests/test_task_context.py::test_a_fresh_node_synced_from_the_log_continues_the_task`):
  a fresh node home of the same person, synced only from the log and its
  `content` branch, gets the brief, the decisions with rationale, the attempts
  and the summaries, and a digest within the hook's limit.
- Agents in desktop worktree sessions with extra directories can start and end
  sessions, record evidence and leave summaries again.
- Task 5b (web) can show briefs and rationale from the same fields; task 8 (Shortcut)
  proposes tasks whose briefs this tool and the hook show, flagged as a
  system's text.
- Readings left open: spec question 0039.
