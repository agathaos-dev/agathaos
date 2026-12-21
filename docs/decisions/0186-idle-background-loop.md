# 0186. The background loop near-free when nothing changed; bounded memory on small instances

- Status: Accepted
- Date: 2026-11-03
- Source: Agatha task "Performance: background sync loop near-free when nothing
  changed; memory on small instances" (`sha256:b4fce89a…`), session
  `sha256:11dfcc2a…`. Builds on records 0182 (pooled stores, a round with nothing
  new writes no projection) and 0184 (request paths).

## Context

`agatha serve` and the hosted server run a loop every minute: flush outboxes,
sync each log over git, push drafts to the person's account, propose queues and
code-overlap dependencies, evaluate close gates. After 0182 a round with nothing
new rebuilt no projection, but it still cost, per log, three `git ls-remote`, a
`git pull` and a `git fetch` (four ssh round trips on a hosted server), a
`CREATE TABLE IF NOT EXISTS` and an `INSERT` into the log-file marks, four
TeamNodes (one per step), an httpx client per linked repository, and six full
projections (`node_key_registered` projected the log from scratch, and so did
planning and the close gates). Acme's server ran out of memory at 512 MB.

Measured with `server/tests/bench_idle_round.py` (one home, two logs of about
1000 events each, Postgres, local bare remotes, so git costs are local ones):

| idle round, two logs | before (main dc194af) | after |
|---|---|---|
| median time | 673 ms | 120 ms |
| network git commands | 6 `ls-remote`, 2 `fetch`, 2 `pull` | 2 `ls-remote` |
| Postgres statements | 22, of which 8 write | 6, none writes |
| projections computed | 12 | 0 |
| RSS over 30 rounds with ingestion on | 113 to 115 MB | 110 MB, flat |

## Decision

1. **One `ls-remote` per log decides.** `LogRepo.probe` reads the remote's `main`
   and `content` branches with one `git ls-remote`, kept for the round. A sync
   round stops right after it when the remote's `main` is the clone's HEAD and the
   node's mark (`node_sync_marks.synced`: the store's stamp and the clone's HEAD
   when the last full round ended) still matches. The stamp is taken before the
   export, so an event stored during a round makes the next one run in full.
   `pull` is skipped when the remote has the clone's HEAD, `ahead` fetches only
   when the tracking ref is behind the probe, and a push updates what the probe
   knows. The node tables are created only by a full round.
2. **The content round stops early** when the log's state, the remote `content`
   branch (from the same probe) and the local content files (names, sizes and
   mtimes, not their bytes) are as the last round recorded in
   `content/.synced`. Only then is the projection read at all.
3. **One TeamNode per log per round** (`serve.team_round`). Queues, overlaps and
   close gates read only the log, the ingested CI runs and the linked clones, so
   they run when the log changed since they last ran, or when ingestion ran in
   the round (every five minutes); `node_key_registered`, planning and the close
   gates read the stored projection (`fresh_state`) instead of projecting.
   `git diff-tree` of a PR commit runs once per commit and process.
4. **No client for an empty outbox**; the account sync calls the account outside
   the drafts lock (a draft made meanwhile stays for the next push) and rewrites
   no draft when the account's chain is already mirrored.
5. **The node relay client** polls `max(seq)` on one connection it keeps
   (`relay.LastSeq`) and opens the team only when a row was stored since.
6. **Memory.** git writes to temporary files and at most 64 MB of its output is
   read back (`gitcmd.MAX_OUTPUT`); the hub keeps at most 256 events per relay
   subscriber and drops one further behind (its node syncs over git and
   subscribes again); the image sets `MALLOC_ARENA_MAX=2`; the server caps
   anyio's threadpool at 8; repository checkouts are partial clones
   (`--filter=blob:none`, every branch kept, since git ingestion walks all of
   them); `/health` opens no database connection and reports the database
   unavailable when the server's last attempt to open a store failed
   (`StorePool.failure`).

## Alternatives considered

- **Compare the remote with `origin/main` only.** The clone's HEAD is what the
  node has imported and exported; a round cut after a pull would otherwise look
  done. The mark records the HEAD with the stamp for that reason.
- **A high-water `seq` alone for the export.** The store's stamp also changes when
  a pending event becomes valid, which a `seq` misses.
- **`/health` with a TCP connect to Postgres.** The postmaster still forks a
  backend per connection and logs an incomplete startup packet each time.
- **`--single-branch` checkouts.** Git ingestion walks every branch and remote for
  session trailers; a single branch would miss commits of open pull requests.

## Consequences

An idle hosted server costs one ssh round trip per log a minute and a few small
queries; planning and the close gates follow the log, not the clock. A log
changed by another process is still seen within a round: its stamp or the
remote's HEAD differs.

Left for later: GitHub ingestion (an ETag on the runs listing, the cursor pinned by queued runs,
up to 50 `commit_runs` per cycle, `retry_deferred` without a bound, two clients
per repository), reading the remote content tree without holding every blob in a
full round, and measuring the image in a 512 MB container with cgroup
`memory.current` split between Python and its git children.
