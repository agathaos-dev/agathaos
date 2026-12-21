# Spec 10 — hooks of other agent tools (Codex first)

Status: proposed for phase 12. Extends spec 03 ("Agent hooks"), which defines
the Claude Code mapping and says Codex and other tools implement the same
mapping where hook support exists. Never invent a tool's hook behavior: each
tool's section cites the documentation it relies on and the date it was read,
and every implementation is tested against recorded payload fixtures from a
real run.

## The tool-neutral contract

Whatever the tool, Agatha needs four moments. A tool without hooks for some of
them still works through MCP and the git trailer (spec 03), with less
recorded.

| Moment | Agatha action (spec 03) | Needed for |
| --- | --- | --- |
| Session start | Inject the current session's task digest, or offer the next queued task, or list open tasks; never start a session (decision 0127) | continuity: a cold agent gets the task context |
| After a tool call | Trace level 3 only: `step.recorded` (redacted command, edited files, reads) | the level-3 trace |
| End of a turn | Flush queued drafts; never end the session | outbox delivery |
| Session end | `session.ended` for the agent's session | closing sessions without the agent's cooperation |

Common rules for every tool:

- `agatha hook <tool> <event>` reads the payload on stdin, resolves the
  project from the payload's working directory (spec 08, "Project
  selection"), exits 0 quickly and never blocks the agent on Agatha failures
  (failures go to `$AGATHA_HOME/hooks.log`).
- The agent key (decision 0052) is the tool's session or thread id from the
  payload, prefixed by the tool (`codex:<session_id>`), so two tools in one
  checkout never share state.
- The `tool` of agent events is the catalog value (`codex`, `cursor`,
  `copilot`, …) or `other:<name>`.
- A hook never returns a blocking decision. Agatha records; gates enforce in
  CI.
- Install writes per-developer configuration only, never a file the
  repository shares (decision 0045), and the MCP server is registered with
  `--tool <tool>`.
- A hook in an unlinked directory, or in a directory whose project cannot be
  resolved, prints nothing and exits 0.

## Codex (OpenAI)

Read 2026-10-28: Codex hooks (`https://developers.openai.com/codex/hooks`,
which redirects to `https://learn.chatgpt.com/docs/hooks`) and Codex MCP
(`https://learn.chatgpt.com/docs/extend/mcp?surface=cli`). Re-read both
before implementing; record the Codex version used for the fixtures.

What the documentation says and this mapping relies on:

- **Configuration.** Hooks are found next to each active config layer, as
  `hooks.json` or a `[hooks]` table in `config.toml`: `~/.codex/hooks.json`,
  `~/.codex/config.toml`, `<repo>/.codex/hooks.json`,
  `<repo>/.codex/config.toml`. Matching hooks from all layers run. Project
  layers load only for trusted projects. Structure: event → matcher group →
  handlers (`type: "command"`, `command`, `timeout` in seconds,
  `statusMessage`, `async`, `additionalContextLimit`).
- **Enabled by default**; `[features] hooks = false` turns them off.
- **Trust.** Non-managed hooks must be reviewed and trusted (`/hooks` in the
  CLI) before they run; trust is tied to the hook's hash, so a changed hook is
  skipped until trusted again.
- **Events used.** `SessionStart` (matcher on `source`: `startup`, `resume`,
  `clear`, `compact`, `fork`), `PostToolUse` (matcher on tool name: `Bash`,
  `apply_patch`, which also matches `Edit` or `Write`, and MCP tools as
  `mcp__server__tool`), `Stop` (matcher ignored), `SessionEnd` (main thread
  ends: archive or delete, normal close, or 30 minutes idle and not open in
  any client; `reason` currently only `other`).
- **Payload.** Common: `session_id`, `transcript_path`, `cwd`,
  `hook_event_name`, `model`; turn-scoped events add `turn_id`.
  `SessionStart` adds `source`; `PostToolUse` adds `tool_name`,
  `tool_use_id`, `tool_input`, `tool_response`; `SessionEnd` adds `reason`.
  `Bash` and `apply_patch` put the command in `tool_input.command`.
- **Output.** `SessionStart`: plain stdout, or JSON
  `{"hookSpecificOutput": {"hookEventName": "SessionStart",
  "additionalContext": "…"}}`, becomes developer context; output beyond about
  2,500 tokens is spilled to a file and the model sees a preview. `Stop`:
  plain stdout is invalid (JSON only); exit 0 with no output continues.
  `PostToolUse` plain stdout is ignored.
- **Timeouts.** Default 600 s; `SessionEnd` defaults to 1 s with a maximum of
  3 s.
- **Coverage.** Shell (`Bash`, including `exec_command`), `apply_patch`, MCP
  and local function tools; hosted tools (web search) are not covered.
- **MCP.** `[mcp_servers.<name>]` in `~/.codex/config.toml` (or a trusted
  project's `.codex/config.toml`) with `command`, `args`, `env`, `env_vars`,
  `cwd`, `enabled`, `startup_timeout_sec`, `tool_timeout_sec`; or
  `codex mcp add <name> -- <command>`.

### Mapping

| Codex hook | Matcher | Agatha action |
| --- | --- | --- |
| `SessionStart` | `startup\|resume\|clear\|compact\|fork` | As Claude Code's SessionStart, printed as `additionalContext` JSON and kept under the 2,500-token preview limit (the digest is already bounded). `compact`: re-inject the current session's digest. `clear`: the new id joins the agent's cleared state (as for Claude Code). `fork`: a new thread; offer, never inherit the parent's session |
| `PostToolUse` | `Bash\|apply_patch` | Level 3 only. `Bash`: redacted `tool_input.command`. `apply_patch`: `file` anchors for the paths the patch touches, parsed from `tool_input.command`; the patch format is not described in the hooks page, so the parser is written against recorded fixtures and records only the command when it cannot parse |
| `Stop` | — | Flush the outbox; print nothing |
| `SessionEnd` | — | `session.ended` for the agent's session. Within the 3 s maximum: post to the daemon with a short timeout, else queue the draft in the outbox and exit |

Differences from Claude Code the implementation must handle:

- **Reads.** Codex has no separate read or search tool in the hook list; reads
  happen through `Bash`. Level 3 records them as commands, without the
  `access: read` steps of decision 0131.
- **`SessionEnd` after 30 minutes idle** ends the Agatha session too; a later
  `resume` gets an offer, and the agent starts a new session on the same task.
- **`SessionEnd` reason** is always `other`, so there is no `clear`
  distinction at session end; `clear` is handled at `SessionStart`.

### Install

`agatha hooks install --tool codex`:

- Writes the four handlers into the user layer, `~/.codex/hooks.json`
  (per-developer; a repository's `.codex/` is shared and needs project
  trust). One stable command, `agatha hook codex <event>`, resolves the
  project per payload (spec 08), so one install serves every linked
  repository and Agatha upgrades do not change the hook's hash.
- Registers the MCP server with `codex mcp add agatha -- agatha mcp --tool
  codex`, or prints the command when `codex` is not on `PATH`.
- Prints that the user must review and trust the hooks with `/hooks` in
  Codex; Agatha never passes `--dangerously-bypass-hook-trust`.
- Merges with existing handlers and replaces only Agatha's own, like the
  Claude Code install.

### To verify with a recorded run before implementing

- The working directory Codex gives a user-level MCP server when `cwd` is not
  set (the docs name the field, not its default). If it is not the session's
  directory, the MCP server cannot resolve the project from it, and the
  install writes `cwd` or asks for `--project`.
- Whether Codex worktrees or forks give hooks a `cwd` inside a worktree, and
  the main-checkout resolution (decision 0132) holds.
- The `apply_patch` command text for add, update, delete and move.
- `session_id` stability across `resume`.

### Acceptance (phase 12)

- Recorded Codex payload fixtures (one per event and source) drive the hooks
  in tests; no live Codex in CI.
- A scripted Codex session produces `session.started` (through MCP),
  `step.recorded` at level 3 and `session.ended`, and its commits carry the
  trailer.
- `SessionStart` output is valid `additionalContext` JSON within the size
  limit.
- `SessionEnd` returns within 1 s with the daemon down (outbox).
- Install is idempotent and never writes inside the repository.
- A cold Codex session continues a task started by Claude Code using only
  Agatha and the code (spec 08, use case 2).

## Other tools, after Codex

In this order, each only after reading its current documentation and
recording fixtures: Cursor, GitHub Copilot (agent mode), then tools users ask
for (`other:<name>`). For each, the section states which of the four moments
the tool supports. Moments it lacks are covered by:

- session start: the MCP server's tool descriptions and
  `agatha_task_context` (the agent calls it when told to continue a task);
- session end: `agatha_end_session`, or `agatha session end` by the person;
  a session nobody ends stays open in the log;
- trace: commits with the trailer and the git-derived history.

No section is written for a tool before its documentation has been read.
