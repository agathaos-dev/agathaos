# Claude Code hook payloads

Stdin payloads of Claude Code command hooks, shaped after the input examples of
the hooks reference (https://code.claude.com/docs/en/hooks, read on 2026-10-22;
the page cites Claude Code v2.1.304): common fields `session_id`,
`transcript_path`, `cwd`, `permission_mode`, `hook_event_name`; `SessionStart`
with `source` and `model`; `PostToolUse` with `tool_name`, `tool_input`
(Bash `command`, Write `file_path` and `content`), `tool_response`,
`tool_use_id`, `duration_ms`; `Stop` with `stop_hook_active` and
`last_assistant_message`; `SessionEnd` with `reason`.

Placeholders `{{cwd}}`, `{{claude_session}}`, `{{command}}` and `{{content}}`
are filled by the test (`node/tests/test_hooks.py`).

`session-start-clear.json` and `session-end-clear.json` are the `/clear` pair
(`source` and `reason` `clear`, hooks reference read on 2026-10-23). A headless
Claude Code 2.1.308 run in a linked worktree (recorded 2026-10-23, the same
binary and `--project-config-root`/`--add-dir` flags the desktop app 3.1623.4
uses) sent `SessionStart` with `session_id`, `transcript_path`, `cwd` (the
worktree), `hook_event_name` and `source: "startup"`, `CwdChanged` with
`old_cwd`/`new_cwd`, and `SessionEnd` with `reason: "other"`; the payload `cwd`
followed `cd`. The hook processes ran with the main checkout as working
directory and had `CLAUDE_CODE_SESSION_ID` (equal to `session_id`), `CLAUDE_PID`
(the Claude Code process, also the parent of its MCP server) and
`CLAUDE_PROJECT_DIR` (the main checkout) in their environment.

## `mcp-roots.json`

What Claude Code 2.1.308 sends a stdio MCP server about its roots, recorded on
2026-10-23 in the same run (tool-use ids and the SDK's signed `requestState`
replaced by placeholders; `{{worktree}}`, `{{add_dir}}` and `{{main}}` are the
worktree, the `--add-dir` directory and the main checkout).

- `server_process`: the server ran in `{{main}}` with `CLAUDE_PROJECT_DIR` =
  `{{main}}`, so neither tells worktrees apart.
- `modern`: against an MCP Python SDK 2.3.0 `MCPServer`, the client opens with
  `server/discover` on protocol 2026-07-28 and declares `roots.listChanged`.
  `ServerSession.list_roots()` raises `NoBackChannelError` there. A tool that
  answers `input_required` with `{"roots": {"method": "roots/list"}}` is called
  again with the same arguments, `inputResponses.roots` (the worktree, then the
  `--add-dir` directory, percent-encoded) and `requestState`.
- `legacy`: a server that does not answer `server/discover` gets the initialize
  handshake (protocol 2025-11-25, `roots.listChanged`), and `roots/list` returns
  the same two roots. No `roots/list_changed` followed a `cd`.

- `add_dir_in_main` (recorded 2026-10-26, same binary, decision 0108): a headless
  run in a linked worktree with `--project-config-root {{main}}`, `--add-dir
  {{add_dir}}` and `--add-dir {{main}}/node`, the flags the desktop app gave a
  phase 6 session (read from its process). On the initialize handshake
  `roots/list` returned the worktree first, then `{{main}}/node`, then
  `{{add_dir}}`: two roots of one repository.

Documented behavior: https://code.claude.com/docs/en/mcp (roots: the session's
launch directory plus `--add-dir` directories), https://code.claude.com/docs/en/env-vars
(`CLAUDE_CODE_SESSION_ID`: an MCP server keeps its spawn id after `/clear` and
may get the startup id on `--continue`; `CLAUDE_PID` in Bash and hook
commands), read on 2026-10-23.

## `mcp-cli.json`

What the Claude Code CLI 2.1.292 does for `claude mcp add --scope local` and
`claude mcp remove --scope local`, recorded on 2026-10-22 with
`CLAUDE_CONFIG_DIR` set to an empty temporary directory (so the developer's
`~/.claude.json` was not touched), in a fresh git repository (`{{main}}`) and
in a linked worktree of it (`{{worktree}}`). Each interaction has the
arguments, exit code, stdout, stderr and the `mcpServers` of every project in
`.claude.json` afterwards. It shows that `add` refuses a name that already
exists (exit 1), that `remove` of a missing name exits 1, and that an `add` run
in a linked worktree is stored under the main checkout's project. The fake
`claude` of `test_hooks.py` replays these messages and exit codes. Documented
behavior: https://code.claude.com/docs/en/mcp (installation scopes, read on
2026-10-22).

## `limits.json`

The output limits Claude Code documents for hook output and MCP tool results,
read on 2026-10-26 (https://code.claude.com/docs/en/hooks, "JSON output";
https://code.claude.com/docs/en/mcp, "MCP output limits and warnings"):
`additionalContext` over 10,000 characters is saved to a file with a
2,000-character preview; an MCP text result over 50,000 characters (or over
`MAX_MCP_OUTPUT_TOKENS`, 25,000 by default) is saved to a file, and a warning
shows above 10,000 tokens. `node/tests/test_task_context.py` checks the
SessionStart digest and `agatha_task_context` against them (decision 0108).

## `post-tool-use-reads.json`

`PostToolUse` payloads of Read, Grep and Glob, recorded on 2026-10-27 from a
headless run of Claude Code 2.1.309 (the binary the desktop app runs, `-p`
with `--setting-sources user --strict-mcp-config` and a recorder hook on the
matcher `Read|Grep|Glob`) in a throwaway repository with `notes.txt`,
`docs/PHASES.md` and `src/limiter.py`. The repository path is `{{cwd}}`, the
session id `{{claude_session}}` and the transcript path generic; everything
else is as sent. They show that:

- the payload has `cwd` (the repository root here), `prompt_id` and `effort`
  besides the documented common fields;
- Read's `tool_input.file_path` is absolute even when Claude asked for a
  relative path, with `offset` and `limit` when given;
- Grep's and Glob's `tool_input.path` stays as given (`src`, `docs`), relative
  to `cwd`, and is absent when they search the working directory; Grep has
  `glob` and `output_mode` when given;
- `tool_response` carries what was read (Read's `file.content`, Grep's
  `content` in `content` mode), which Agatha never records.

Documented behavior: https://code.claude.com/docs/en/hooks ("PreToolUse
input": the `tool_input` fields of Read, Glob and Grep; "PostToolUse input";
matchers made of letters and `|` are exact tool names), read on 2026-10-27.
`node/tests/test_trace_reads.py` runs them through the hook (decision 0131).
