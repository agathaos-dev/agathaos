# 0144. The relay

- Status: Accepted
- Date: 2026-10-28
- Source: Agatha task "Phase 13: relay (event stream per project over
  WebSocket; git stays the source of truth)" (`sha256:4724480e…`), session
  `sha256:16954c9c…`. Implements decision `sha256:41c05d08…` (the customer's
  git log stays the source of truth; the server is one more node and a relay).

## Context

- Spec 07 "Relay": a node posts the events it writes to the server, the
  server verifies them in core and fans them out over WebSocket to the
  subscribed nodes of the project; subscribers store them like git events and
  sync git less often; the server pushes relayed events to git.
- Phase 9 (organizations and projects) runs in parallel and there are no
  project events yet. The team log plays the project; the routes keep the
  `/api/t/{team}` prefix that phase 10 renames.
- The event format does not change.
- uvicorn serves WebSockets only with `websockets` or `wsproto` installed, and
  neither was a dependency.

## Decision

- **Routes** on the server (`agatha_server.relay`), ahead of the web app's
  catch-all: `POST /api/t/{team}/events/relay` and the WebSocket
  `/api/t/{team}/events/stream`.
- **Authentication by node key.** `Authorization: Agatha-Node key=…, ms=…,
  sig=…`, an Ed25519 signature over `agatha-relay`, the team, the method and
  path, the key id and the time. The key must be a node key in the server's
  projection, not revoked; its public key comes from its `key.registered`.
  The time must be within 5 minutes of the server's clock. Login cookies are
  not accepted yet.
- **Fan-out of valid events only.** A posted event is stored like any received
  event (valid, pending or invalid; invariant 2). Only rows that are valid
  after the append are fanned out: the event itself and the pending events it
  resolved. Invalid and pending events are never fanned out. The server does
  not fan out events it imports from git.
- **The server's push to git is its sync.** The sync loop already exports every
  valid event the clone lacks, so a relayed event reaches git at the server's
  next round, whether or not its writer pushed. No separate push path.
- **Node side** (`agatha_node.relay`): `agatha relay set <origin>` stores the
  relay in the team's config. `agatha serve` runs one `RelayClient` per such
  team: it subscribes, stores each relayed event with `LogStore.append`, and
  every 0.2 s posts the valid rows stored since it started that it neither
  received from the relay nor imported from git. Rows are read from the
  database, so events written by the CLI, hooks and MCP in other processes
  are posted too. It reconnects with a backoff of 1 to 30 s.
- **Slower git while subscribed.** While every relayed team is subscribed the
  sync loop waits up to 5 intervals, checking each interval, so a relay that
  goes down brings the git sync back within one interval.
- **Dependency** `websockets>=17.2,<17.3` in the node package: uvicorn's
  WebSocket server and the node's sync client.

## Alternatives considered

- **Events sent over the WebSocket instead of a POST.** One connection, but no
  per-event verdict for the writer and harder tests. Rejected.
- **Server-Sent Events** (`sse-starlette` is already in the lock). Spec 07
  says WebSocket. Rejected.
- **Hooking every write path to post at once.** Writes come from several
  processes (CLI, hooks, MCP, web). Polling the database from the serve
  process covers them all. Rejected.
- **An explicit server push of relayed events.** It duplicates the sync's
  export. Rejected.

## Consequences

- Nodes that set a relay see each other's events within seconds; with the relay
  down they lose only latency, and git keeps converging them.
- The server stores every posted event, so a registered node can add invalid
  rows; they stay flagged and are never fanned out.
- The server's push of relayed events waits for its next sync round
  (`AGATHA_SYNC_INTERVAL`, 60 s by default).
- Left for later:

  - login-cookie subscriptions for the web app (phase 15) and project ids in
    the paths (phase 10);
  - fanning out events the server imports from git;
  - a bound on a slow subscriber's queue, which today grows until the
    connection closes.
