# 0052. Per-agent session state, keyed by the agent's own id

- Status: Accepted
- Date: 2026-10-23
- Source: Agatha decision `sha256:40b80c998ae05eb1c4e2e4f72f706751f191b9fa3b3fa1df1f6af334699d18b7`,
  signed by Luis with choice 0 (`decision.signed`
  `sha256:d5b967791b04bd732be014468fe015d251429e259ecba0f9fad6e0c645ac2ca3`);
  task "Per-agent Agatha session state" (`sha256:38552a27…`); signal
  `sha256:2acf6060…`; design note `docs/dogfood/mcp-repo-in-worktrees.md`

## Context

`.agatha/current-session` held one session per checkout. On 2026-10-22 several
Claude Code sessions ran at once, in the main checkout and in worktrees under
`.claude/worktrees/`. Every `agatha mcp` process ran with the main checkout as
its working directory, so `agatha_start_session` from a worktree overwrote the
main checkout's marker. Worktree commits got no `Agatha-Session` trailer,
commits in the main checkout got another agent's, MCP attempts and evidence
went to whatever session the main checkout named, and a `SessionEnd` ended
another agent's session. Four sessions were left open, with no way to end
them by id.

Observed with Claude Code 2.1.308 (desktop app 3.1623.4), recorded in
`node/tests/fixtures/claude-code/`:

- The MCP server and the hook processes run in the main checkout;
  `CLAUDE_PROJECT_DIR` is the main checkout in worktree sessions.
- `CLAUDE_CODE_SESSION_ID` is set per session in the MCP server, the hooks and
  Bash commands, and equals the hook payload's `session_id`. `CLAUDE_PID` is
  set in hooks and Bash (documented), not in the MCP server, whose parent
  process is Claude Code.
- The hook payload's `cwd` is the worktree and follows `cd`.
- MCP roots are the worktree plus the `--add-dir` directories.
- Documented caveats: after `/clear` the MCP server keeps its spawn id while
  hooks and Bash get the new one; on `--continue`, or `--resume` without an
  id, the MCP server may get the startup id.

## Decision

The signed alternative 0:

- **Agent key.** An agent is known by its Claude Code session id, from the hook
  payload or `CLAUDE_CODE_SESSION_ID`. Its state is
  `<repo>/.agatha/agents/<key>.json`: its Agatha session (id, task, tool, trace
  level) or none, its `CLAUDE_PID`, and its other ids after `/clear`. The
  folder has a `.gitignore` of its own (`*`), so clones whose
  `.agatha/.gitignore` is tracked need no change.
- **Lookup.** The trailer reads `AGATHA_SESSION`, then the committing agent's
  file. MCP tools, hooks and `agatha session` read the agent's file. The
  checkout's `.agatha/current-session` is only for callers without a key (a
  person's terminal, tools without a session id). An agent with a key never
  reads another agent's state, nor the checkout's.
- **MCP repository.** Write tools resolve the agent's repository from the
  client's roots (decision 0053 for how), never from the server's working
  directory while roots are available. A session tool, or a tool given `files`,
  fails with the reason unless exactly one linked repository is among the
  roots.
- **`/clear`.** `SessionEnd` with reason `clear` keeps the Agatha session and
  marks the file; `SessionStart` with source `clear` and the same `CLAUDE_PID`
  adds the new id to that file. Any other `SessionEnd` ends the agent's own
  session and removes its file.
- **`--continue`.** If the MCP server's id matches no file, session tools fail;
  the error names the session of the file whose `CLAUDE_PID` is the server's
  parent process, and points to `agatha session end --session`.
- **By id.** `agatha session end --session ID [--summary]` ends a started agent
  session of the node's person with the tool that started it, and drops local
  markers naming it. `agatha signal handle SIGNAL --action TEXT` drafts
  `signal.handled` for the Sign page, with the inbox's checks (decision 0054).

No event format changes: the state is local to the clone.

## Alternatives considered

The other alternatives of the signed decision:

1. A machine-wide map in `$AGATHA_HOME`, written by the hooks, that the MCP
   server reads for both its repository and its session. It works without
   roots, but the MCP server then depends on the hooks being installed, and the
   state lives outside the clones and needs pruning.
2. Explicit `path` and `session` arguments on the MCP tools, plus
   `AGATHA_SESSION` in `CLAUDE_ENV_FILE`. It relies on the agent, and a session
   started after `SessionStart` cannot reach that file.
3. One session per checkout, fixing only the MCP repository with roots. It does
   not fix two agents in one folder (signal 2acf6060).

## Consequences

- Parallel agents in one checkout and across worktrees keep their own sessions;
  `node/tests/test_agent_sessions.py` scripts both.
- The MCP server needs a client with roots, or `--path`, to act in a worktree.
  Codex and other clients without roots keep the server's repository.
- `agatha session` run inside a Claude Code shell now uses the agent's file,
  not the checkout's marker.
- Known limits: after `--continue` the MCP server's session tools fail (with
  the session named) until a session is started or ended by id. Any
  `SessionEnd` other than `clear`, quitting the desktop app included, still
  ends the agent's session.
- The daily runtime gets this after `main` moves and the runtime is updated
  (`docs/dogfood/runtime.md`); until then the bug is live there.
