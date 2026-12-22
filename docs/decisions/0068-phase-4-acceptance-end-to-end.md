# 0068. Phase 4 acceptance end to end: a real MCP server, one test per criterion, invalid events listed

- Status: Accepted
- Date: 2026-10-23
- Source: Agatha session on task "Playwright: propose via MCP, sign in the
  web, decision in force"
  (`sha256:7259c200082b90fd0a6b6579e13d11fd5c623e58a59d9be01a88ebfdc79128a9`);
  for review in its PR

## Context

Phase 4 has five acceptance criteria (`docs/PHASES.md`). Before this task:

- The Playwright test `test_e2e_passkey.py::test_passkey_flow_in_chromium`
  covered the supersession chain and the deciders-only signal inside one long
  flow. Its agent was the node's `POST /agent/events`, called with httpx, not
  an MCP server.
- The MCP tests (`test_mcp.py`, `test_agent_sessions.py`) ran the server in
  process (`build_server` and `Client(server)`). No test started `agatha mcp`
  the way Claude Code does: a separate process over stdio, its own
  environment, the repository given as a root.
- No test covered "A node-key-signed person event is rejected end to end".
  Core rejects such an event (`scheme_not_allowed`, or `key_class_mismatch`
  when it claims the passkey scheme; `spec/vectors/structural.json`), but
  nothing followed it through the node, the log, the inbox and the web.
- SPEC section 8 says "Invalid events are stored and listed". The node stored
  them, and `team.invalid_rows` was written "for listing", but nothing called
  it. `agatha sync` only counted them ("imported: 1 invalid").

## Decision

- **One module, one named test per criterion.** `node/tests/test_e2e_phase4.py`
  has four tests, each named after its criterion. The second passkey is in
  `test_e2e_members.py` (#29). Each test founds its own team in the browser,
  with a passkey, the founder's roles and the node key. Each test takes about
  2 s, and the four take 11 s locally.
- **The agent is a real `agatha mcp` process.**
  - The command is the one `agatha hooks install` registers for Claude Code:
    `<python> -m agatha_node mcp --tool claude-code`.
  - The MCP SDK client (2.3.0) starts it over stdio. Its working directory is
    not the repository. The environment carries `AGATHA_HOME`,
    `AGATHA_API_URL` (the test's daemon) and `CLAUDE_CODE_SESSION_ID`, plus
    the test's git isolation. Nothing else is inherited beyond the SDK's
    defaults.
  - The client lists the linked repository as its only root. The connection
    negotiates protocol 2026-07-28, and the roots arrive through
    `input_required`, as with Claude Code 2.1.308 (decision 0053).
  - The client runs in an anyio blocking portal, a thread with its own event
    loop, next to Playwright's sync API. One server process serves the whole
    test, as one serves a Claude Code session.
  - A failing assertion inside the client's context closes the client
    normally first, then is raised as itself rather than inside the SDK's
    task group.
- **"Rejected end to end" means four things:**
  1. No agent-facing path signs a person event. No MCP tool name has "sign",
     and `POST /agent/events` answers 403 to a person actor and to an agent
     actor with `decision.signed`.
  2. A forged event that reaches the node anyway is stored as invalid with
     its reason and listed. The test forges two `decision.signed` for the
     node's person with the node key on disk: one posted to
     `POST /api/t/{team}/events` (422, `scheme_not_allowed`), one committed
     into the log remote by plain git and imported by `agatha sync`
     (`key_class_mismatch`).
  3. The forged events are never applied. The decision stays proposed in the
     API, the projection, the inbox, the Decision view in Chromium and the
     agent's `agatha_decisions_for`.
  4. The node never pushes them to the log. The passkey's signature then
     takes effect alone, and `agatha verify` passes.
- **Invalid events are listed by the node.**
  - `GET /api/t/{team}/invalid` returns `team.invalid_rows`: `seq`, `id`,
    `type`, `reason` and `detail`, in arrival order.
  - `agatha verify` prints them after its checks and still exits 0. A kept
    invalid event is not a verify problem.
  - The web and the inbox do not show them. Whether deciders should be told is
    spec question 0017.
- **CI** runs every e2e-marked test: `uv run pytest -m e2e node/tests`. Before,
  it listed the files one by one.

## Alternatives considered

- **Extend `test_passkey_flow_in_chromium`.** It is already one long flow, and
  a failure there does not say which criterion broke. It stays as the tour of
  the web app.
- **Run the MCP server in process, as `test_mcp.py` does.** That skips the
  `agatha mcp` entry point, stdio framing, the environment-based agent key and
  root resolution across processes, which are what Claude Code exercises.
  The in-process tests stay for the tools' unit behavior.
- **`anyio.run` per tool call.** Each call would start a new server process
  and a new MCP session. Real agents keep one per session.
- **Check invalid events in the store only, from the test.** That leaves
  SPEC's "listed" unimplemented, and a person at a terminal would have no way
  to see why `agatha sync` imported something invalid.
- **Show invalid events in the web, or as an inbox item.** Who is told, and as
  what, is a product and spec choice. Invalid events are outside the
  projection and are not pushed, so each node sees only its own. Raised as
  spec question 0017 instead.

## Consequences

- Phase 4's criteria are demonstrated by tests that fail on their own. The
  MCP entry point, its environment and root resolution are now tested as a
  separate process.
- The web job runs five e2e tests instead of one: about 16 s locally, most of
  it Chromium. A new `test_e2e_*.py` module marked `e2e` runs in CI with no
  workflow change.
- `GET /api/t/{team}/invalid` is a new read route, under the same access as
  the other reads (loopback, or the API token).
- `agatha verify` output gains lines after its checks when invalid events are
  stored. Its exit code is unchanged.
- The forging helper signs a person event with a node key. It lives only in
  the test module (docs/ARCHITECTURE.md, invariant 4: nothing outside `tests/`).
