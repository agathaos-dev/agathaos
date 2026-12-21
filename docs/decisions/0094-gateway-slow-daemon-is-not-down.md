# 0094. The agent gateway: a slow daemon is not a down daemon

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "Flaky e2e: gateway sees the daemon as down
  and queues to the outbox"
  (`sha256:646d9b5c47efa4293bbe7fe140627551ffbc9ab1be8e377bbacb387686e9a4ed`),
  phase 5 maintenance; for review in its PR

## Context

Decision 0034: the gateway posts agent drafts to the daemon. When the daemon is
down, it queues them in the outbox, or signs `session.started` in-process. Until
now "down" meant any transport error within a single 1 s budget (`TIMEOUT_S`)
that covered connecting, sending and reading the answer.

The phase 4 e2e tests failed in about one CI run in three. The result was
`{'status': 'queued', 'note': 'the Agatha daemon is down; queued in the outbox'}`,
or `KeyError: 'id'` on that same result. Runs: 40145786381, 40144998611,
40112120094, and attempt 1 of 40112346142 and of 40073932799.

A diagnostic branch ran the e2e step 32 times on GitHub runners (run
40155333596). Its probe timed every request and dumped every thread's stack when
a request took more than 0.5 s. Results:

- 511 agent POSTs: median 8 ms, 90th percentile 13 ms, maximum 1.213 s.
- The 1.213 s POST was `store.append` (0.648 s) then `TeamNode.refresh`
  (0.561 s). Both stacks stopped at a SQLite commit: `with self.conn:` in
  `SQLiteEventStore.append`, and `write_tables`. The gateway gave up at 1.002 s
  with `ReadTimeout` and queued the draft. The daemon answered 201 at 1.213 s
  and stored it.
- Every request over 0.5 s, on any route, was waiting in a SQLite commit
  (rollback journal, fsync). None was waiting in git.
- The same tests never failed on macOS with 24 busy loops, nor in 20 runs in a
  2-CPU Linux container (the Playwright 1.64 image). There a commit takes
  milliseconds.

So the daemon was up but slow to commit on the runner's disk. The gateway took
a slow answer for a down daemon. Queueing a draft that the daemon goes on to
store also records it twice once the outbox is flushed.

## Decision

- The daemon is **down** when it does not take the connection within
  `CONNECT_TIMEOUT_S` (1 s). On loopback, a stopped daemon refuses at once.
- Once connected, the gateway waits up to `ANSWER_TIMEOUT_S` (10 s) for the
  answer. That covers SQLite's busy timeout (5 s) plus a few slow commits.
- Unchanged: a transport error, or an answer of 5xx, 401 or 404, still sends
  the draft to the outbox (`session.started` is signed in-process).

## Alternatives considered

- Keep 1 s and let the tests accept `queued`. This hides a false verdict that
  agents also get in real use, and it keeps the duplicate.
- Retry the POST. A retry after a timeout resends a draft the daemon may have
  stored already.
- Make commits faster (SQLite WAL, `synchronous=NORMAL`). This means fewer
  fsyncs per commit, but it changes the store's durability and concurrency, so
  it needs its own decision. Even with it, the gateway would still need to tell
  slow from down.
- Never queue a draft once the daemon has it, and report an unknown outcome
  instead. These are the right semantics for an answer that never comes, but
  every caller would change (MCP tools, hooks, CLI), so it is left for later.
  With a 10 s limit it only matters for a stuck daemon.

## Consequences

- A tool call or hook waits for a slow daemon's answer for up to 10 s instead
  of 1 s. A stuck daemon (it takes connections but never answers) delays each
  call by 10 s before the draft is queued. The hooks `agatha hooks install`
  writes have a 30 s timeout.
- With no answer after 10 s the draft is still queued, so a stuck daemon that
  stores it later records it twice.
- `node/tests/test_gateway.py` checks both cases: a daemon whose commit takes
  1.25 s gets its answer through and nothing is queued; a port where nothing
  listens counts as down.
