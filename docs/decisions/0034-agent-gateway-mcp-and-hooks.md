# 0034. Agent gateway, MCP SDK 2.3 and the Claude Code hook mapping

- Status: Accepted
- Date: 2026-10-22
- Source: phase 3 worker session (MVP run authorized by Luis Fuentes); listed in the phase 3 report for review

## Context

Phase 3 (`docs/specs/03-mcp-and-hooks.md`) adds an MCP server, agent hooks and a
commit trailer. Checked on 2026-10-22:

- MCP Python SDK `mcp` 2.3.0 (PyPI, 2026-10-02; README at tag v2.3.0): servers
  are `mcp.server.MCPServer` with `@server.tool()`; `mcp.Client` connects to an
  `MCPServer` instance in-process for tests. Its new dependencies (jsonschema
  4.26.0, pyjwt 2.15.1, sse-starlette 3.5.0, mcp-types 2.3.0, ...) are all at
  least a week old.
- Claude Code hooks reference (https://code.claude.com/docs/en/hooks): command
  hooks get JSON on stdin with `session_id`, `transcript_path`, `cwd`,
  `hook_event_name`; `SessionStart` adds `source` (startup, resume, clear,
  compact, fork) and its plain stdout or
  `hookSpecificOutput.additionalContext` reaches the model; `PostToolUse` adds
  `tool_name`, `tool_input` (Bash: `command`; Edit/Write: absolute
  `file_path`), `tool_response`; `Stop` runs each time Claude finishes a
  response; `SessionEnd` adds `reason` (clear, resume, logout,
  prompt_input_exit, other) and has a 1.5 s default budget. Exit 0 is success;
  other codes are non-blocking errors except 2. Settings: `hooks` → event →
  `[{matcher, hooks: [{type: "command", command, timeout}]}]`.

## Decision

- `agathaos` depends on `mcp>=2.3.0,<2.4`.
- **Gateway.** MCP tools, hooks and `agatha session` send agent drafts to the
  daemon (`POST /api/t/{team}/agent/events`, URL from `AGATHA_API_URL` or
  `http://127.0.0.1:7340`). When the daemon is down: drafts whose id is needed
  at once (`session.started`, for `.agatha/current-session` and the trailer)
  are signed in-process; the others go to `<repo>/.agatha/outbox/` and are
  emitted, in file order, by the next gateway call that reaches the daemon and by
  `agatha sync`. Reads use the daemon or, when it is down, the projection
  in-process.
- **Redaction** of every string in agent drafts happens in the gateway (with
  the agent's environment) and again in the emitter for agent events (with the
  daemon's environment).
- **Hook mapping.** `SessionStart`: if `.agatha/current-session` names a session
  not ended, inject its task context; else if the person's confirmed queue has a
  task, start a session on it; else tell the agent to call
  `agatha_start_session`. `PostToolUse`: at trace level 3 only,
  `step.recorded` with the redacted Bash command or the touched file as
  anchors. `SessionEnd`: `session.ended` and clear `current-session`. `Stop`
  only flushes the outbox, because it runs after every response, not at the end
  of a session. Hooks always exit 0 and log failures to
  `$AGATHA_HOME/hooks.log`.
- (Superseded by decision 0045: per-developer config in
  `.claude/settings.local.json` and Claude Code's local MCP scope.)
  `agatha hooks install --tool claude-code` writes the hooks to
  `.claude/settings.json` and the MCP server to `.mcp.json` (project scope,
  meant to be committed; format from https://code.claude.com/docs/en/mcp), both
  calling `agatha` on `PATH` (override with `--command`). Git hooks live in the
  clone's hooks directory and call `<python> -m agatha_node` with the
  interpreter that installed them. An existing git hook not written by Agatha is
  never overwritten.

## Alternatives considered

- Emitting everything in-process: loading the store on each hook can exceed
  the 1.5 s `SessionEnd` budget on large logs.
- Outbox for `session.started` too: its id (hash of the signed body) would be
  unknown until the flush, so commits made meanwhile would carry no trailer.
- `Stop` → `session.ended`, as the spec table suggests: it would end the
  session after the first answer.

## Consequences

Outbox drafts are signed when flushed, so their clock is the flush time. Summaries
for `session.ended` need separable content with scope keys, which is deferred.
