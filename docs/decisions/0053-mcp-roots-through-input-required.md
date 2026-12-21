# 0053. MCP roots through `input_required` on 2026-07-28 connections

- Status: Accepted
- Date: 2026-10-23
- Source: implementation of decision 0052 (Agatha decision `sha256:40b80c99…`);
  recording in `node/tests/fixtures/claude-code/mcp-roots.json`

## Context

Decision 0052 has the MCP server read the client's roots. Claude Code 2.1.308
opens a stdio connection with `server/discover` on protocol 2026-07-28, and the
MCP Python SDK 2.3.0 serves that era. On it the server has no back-channel:
`ServerSession.list_roots()` raises `NoBackChannelError`, and the SDK marks the
roots capability deprecated (SEP-2577). The client still declares
`roots.listChanged`. On the older initialize handshake the server can send
`roots/list` itself.

Recorded on 2026-10-23: a tool that returns `InputRequiredResult` with
`input_requests = {"roots": ListRootsRequest()}` is called again by Claude Code
with the same arguments, `inputResponses.roots` (the worktree and the
`--add-dir` directories) and the echoed `requestState`. No client-to-server
notification exists on 2026-07-28, so `roots/list_changed` cannot refresh a
cache there.

## Decision

Each write tool of `agatha mcp` takes the SDK's `Context` and asks for roots
on every call:

1. a client without the roots capability: no roots (the server's repository);
2. roots already in `input_responses`: use them;
3. otherwise `list_roots()` (initialize handshake);
4. on `NoBackChannelError`: return `input_required` for `roots/list`.

Roots are not cached: one extra in-process round per write call costs
milliseconds and never goes stale. `file://` URIs are percent-decoded.
Anticipated failures raise `ToolError`, the only exception whose message the
SDK shows the agent; other exceptions reach it as
`Error executing tool <name>`. That also applies to the read tools' existing
"no task" and "pass anchor or task" errors.

## Alternatives considered

- Pin the server to the initialize handshake: the SDK picks the era from the
  client's first request, and the 2026-07-28 era is where clients move.
- Cache roots per server process: stale after `/add-dir`, with no
  `list_changed` on 2026-07-28.
- Elicitation or a `path` tool argument: they ask the agent, or the person,
  for what the client already knows.

## Consequences

- Tests drive both eras: the SDK's in-process `Client` in `auto` mode
  (2026-07-28, `input_required`) and in `legacy` mode (back-channel).
- If a later SDK or Claude Code drops roots on 2026-07-28, write tools fall
  back to the server's repository only when the client stops declaring the
  capability; a declared capability without an answer fails visibly.
