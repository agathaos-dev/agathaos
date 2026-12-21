# 0182. Hosted requests on a small instance: pooled stores, one projection per log change, sessions checked outside their lock

- Status: Accepted
- Date: 2026-11-02
- Source: Agatha task "Hosted server slow for a signed-in person and restarting
  on 512 MB: profile and fix (Acme)" (`sha256:29b64426…`), signal
  `sha256:25db630d…`.

## Context

Acme's server (Render, 0.5 CPU / 512 MB, Postgres 0.1 CPU / 256 MB) was slow
for a signed-in person and fast without a session. Reproduced locally with
`server/tests/bench_signed_in.py --docker` (the image in a container with
`--cpus 0.5 --memory 512m`, Postgres with `--cpus 0.1 --memory 256m`, an
organization log and one project log of 1,000 events) and profiled with cProfile
in process. Where the time went, per signed-in request:

1. **Every `TeamNode` opened a new Postgres store**: a connection, the schema's
   advisory lock and DDL, and a read and parse of every row to build the store's
   index. A request opened 3 to 7 of them (the session check opens the logs of
   every login, then the route opens its own), about 60 to 80 ms each on an idle
   laptop.
2. **The account-session check held the sessions' process-wide lock** while it
   opened those logs, so the web app's parallel requests ran one after another;
   each use of the sessions also connected to Postgres again.
3. **After any new event, every concurrent request rebuilt the projection** and
   rewrote the same tables, and `TeamNode.sync()` rewrote them every sync round
   even when the log had not changed: the CPU spike once a minute.
4. Each `fresh_state` read every projection table back (about 20 ms of rows and
   JSON at 1,000 events), about four times per request.

Memory did not reproduce the restart: the server's cgroup memory stayed between
80 and 115 MB, and 167 to 177 MB with `agatha verify` running beside it, before
and after this change. The commands run in Render's Shell before the restart are
not known; see "Not found" below.

## Decision

- **Pooled stores** (`agatha_node.team.StorePool`): a closed `TeamNode` gives
  its Postgres store back to a process-wide pool (4 per log, 12 in all, oldest
  closed first) instead of closing it. The next `TeamNode` of that log borrows
  it, exclusively, and calls `LogStore.catch_up(stamp)`: one query compares the
  rows' stamp (rows by status, last `seq`, the table's oid); when rows were only
  added it reads just those, otherwise every row again. SQLite stores are not
  pooled (their connections belong to one thread).
- **One projection per change of the log**: `fresh_state` rebuilds under a
  per-team lock, so requests arriving together after a new event wait for one
  rebuild; a sync round that found nothing new uses `fresh_state` instead of
  `refresh`. The last projection per team is kept in memory as JSON, keyed by
  what the tables are checked against (projection version, event count, last
  id), and each caller parses its own copy (about 1 ms). One small query on
  `projection_meta` still confirms the tables, so tables another process dropped
  or wrote with another core are rebuilt.
- **Sessions checked outside their lock**: `AccountSessions._use` reads the
  session under the lock, checks its logins against the logs without it, and
  stores the outcome under it again (a login another request removed meanwhile
  stays removed). On Postgres the sessions keep one connection.
- **The sync loop logs one line per round**: `sync round: <ms> ms[ with
  ingestion]; next in <s> s`.

The projection itself, the event format and the store's validation are
unchanged. `catch_up` uses the same `_accept` as `append`.

## Alternatives considered

- **Pooling alone, with a full re-read on any change**: single requests fell to
  20 to 110 ms, but a parallel page load still took 0.7 to 1.3 s.
- **Sharing one in-memory `State` between callers**: cheapest, but a caller
  that changes the doc would change every later answer; a parsed copy costs
  about 1 ms.
- **A bigger instance**: not needed for these targets.
- **`psycopg_pool`**: a new dependency for what a dozen lines do, and it would
  not keep the store's index, which is most of the cost.

## Consequences

### Results

`bench_signed_in.py --docker --events 1000`, medians of 5 rounds, ms
(before: main at 85431a6; after: this change). "Link session" is an account
session opened by a sign-in link (a `Login` with no passkey), like the server
person's session on Acme's server:

| request | before | after |
|---|---:|---:|
| node info (`/api`) | 203 | 12 |
| `/api`, link session | 200 | 7 |
| inbox | 394 | 11 |
| drafts | 305 | 8 |
| board | 514 | 13 |
| organization | 305 | 9 |
| page load (the six at once) | 1,995 | 161 |
| sign options | 704 | 18 |
| signature | 680 | 169 |

Postgres round trips of each request once warm (`bench_signed_in.py
--database-url`, in process, counting `psycopg.connect` and every statement):

| request | connections before | after | statements before | after |
|---|---:|---:|---:|---:|
| node info (`/api`) | 4 | 0 | 36 | 12 |
| `/api`, link session | 3 | 0 | 24 | 8 |
| drafts | 6 | 0 | 48 | 15 |
| inbox | 6 | 0 | 48 | 15 |
| board | 6 | 0 | 48 | 15 |
| sign options | 9 | 0 | 78 | 21 |
| signature | 8 | 0 | 71 | 25 |

Each connection before also took the store's process-wide advisory lock, ran
the schema's DDL and read every row of the log. On Acme's server after its move
to 1 CPU / 2 GB, `GET /api` with the server person's session took 7.46 s to the
first byte and 0.4 s without a session, with logs of 4 and about 10 events: the
cost is per connection, not per event. A connection to Render's Postgres (TLS, a
backend process on 0.1 CPU) costs far more than to a local container, so the
three to nine connections per request were most of those seconds; the
benchmark cannot reproduce Render's network, so the fix is pinned by
`test_a_signed_in_request_opens_no_connection_once_warm` (no connection at all
once warm, for a passkey and a link session) rather than by a time.

Steady memory 83 MB before, 80 MB after; at most 116 MB during requests;
171 / 182 MB with a CLI process; no OOM kill or restart in either run. The
targets of the task (drafts under 500 ms, any page under 1 s, steady memory under
350 MB, no restart with a CLI beside the server) are met on 0.5 CPU / 512 MB, so
the documented minimum stays. A sync round with nothing new took 270 to 290 ms
of the container's 0.5 CPU. `test_e2e_hosted.py` now also runs with the
server's logs and sessions in Postgres, so a regression there no longer hides
behind SQLite.

### Not found

The restart at 21:48:51 is not explained by these runs: memory never passed
180 MB here. What remains to check on Acme's server, without changing it: which
`agatha-render agatha` command ran in the Shell (Render's Shell runs in the
service's container, so its memory counts against the 512 MB), the size of the
repositories in `AGATHA_REPOS` (checkouts and ingestion run in the server's
process), and whether Render's memory graph counts page cache.
