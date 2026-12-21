# 0185. Core store and projection: linear append, diffed projection tables, a canonical fast path

- Status: Accepted
- Date: 2026-11-03
- Source: Agatha task "Performance: core store and projection (quadratic append,
  table rewrite, canonical fast path, indexes)" (`sha256:f1f3041c…`), after
  decision record 0182 (PR #121, `LogStore.catch_up`).

## Context

Read-only audits at main 85431a6 found the core's costs growing with the log
faster than the log: appending 10,000 events took 14 s on Postgres (4.5 ms per
event at 30,000), and a refresh after one new event (`project()` and
`write_tables`) took 423 ms at 10,000 events and 1.9 s at 30,000. Local nodes use
SQLite, where these costs hid behind fast round trips. `core/tests/bench_core.py`
measures them on logs built by `core/tests/biglog.py` (a deterministic team log
with tasks, proposals, decisions and their signatures and supersessions, queues,
dependencies, sessions, deliveries, evidence and signals, with concurrent
branches).

## Decision

Output stays byte-identical: `core/tests/test_performance.py` pins the digests of
the State that main d2e3324 projects from 1,000 and 10,000 events (whole and up
to the middle event), and the spec and projection vectors and the permutation
tests pass unchanged. The event format does not change.

- **Store, history checks.** Each valid event keeps a bitmask of the declaring
  events (key registrations, origins, RP IDs) it has in its causal history or is:
  its parents' masks, plus its own bit when it declares something. The structural
  check filters registrations and origins by membership instead of walking the
  history once per declaring event (`is_ancestor`), which made append quadratic.
  Declaring events are few, so the masks stay small.
- **Store, round trips.** `get` serves valid ids from the index (the canonical
  bytes of the event, a fresh parse for the caller); other ids still query.
  `append` knows the digests of every row, so a copy costs one query and a new
  event one statement: `INSERT … ON CONFLICT (digest) DO NOTHING`, which returns
  the existing row when another store added the same bytes first (before, that
  raised). `append_many` appends in one transaction and reads the index again if
  it fails; pending rows a new event unblocks are read in one query; `heads()`
  is kept as events are accepted.
- **Projection tables.** `write_tables` no longer drops and recreates the tables
  (an ACCESS EXCLUSIVE lock on Postgres, and every entity serialized each time).
  Tables are made once (`CREATE TABLE IF NOT EXISTS`, on the first write that
  finds them missing or from an earlier core) and written as a diff: deleted and
  changed rows only, by a 16-byte digest of each value's `json` encoding (C, not
  the canonical form, which is computed only for rows that changed). Each write
  leaves a random token in `projection_meta` (key `projection_writer`, left out of
  the State `read_tables` returns); the process remembers what it wrote under that
  token (32 sets of tables at most), whatever `Database` object wrote it, since the
  node makes one per `TeamNode`. Tables whose token the process does not know get
  every row written: another process wrote them, `read_tables` read them (so
  `agatha verify --repair` rewrites rows changed by hand), or an earlier core
  rewrote them (it drops `projection_meta`, token and all). Writers wait for each
  other (`LOCK TABLE projection_meta IN EXCLUSIVE MODE` on Postgres, the write lock
  on SQLite); readers do not wait.
  `has_tables` is remembered per `Database` once true.
- **Canonical form.** One pass checks and serializes plain values whose text is
  ASCII (always NFC, no surrogates), with keys sorted directly (ASCII sorts the
  same by UTF-16 units); anything else goes through the reference's checks and
  serializer, so errors keep their messages and order. Non-ASCII text is checked
  with `unicodedata.is_normalized`. Strings are escaped with
  `json.encoder.encode_basestring`, the function `json.dumps(…,
  ensure_ascii=False)` calls, without building an encoder each time.
- **Projection hot spots.** The inbox serializes items only to break ties of
  severity and opening event; queue proposals keep, per person, the proposals not
  replaced yet; `_task_docs` indexes PRs and confirmed dependencies by task; an
  evaluation's outcome is serialized once; `is_anc(a, e)` answers false when `a`
  is not before `e`; the inbox computes whether a confirmation saw a queue
  proposal only for open proposals; `queues.unblocks` no longer creates an empty
  set per task; the RP ID check is cached on its inputs.

## Measurements

`uv run python core/tests/bench_core.py --database-url …` on this Mac (Postgres 17
on loopback, fsync on), before at main d2e3324 and after:

| Postgres | 1k before | 1k after | 10k before | 10k after | 30k before | 30k after |
|---|---|---|---|---|---|---|
| append, one by one | 452 ms | 361 ms | 13.5 s | 1.7–3.3 s | 136.5 s | 4.7 s |
| `append_many` | — | 149 ms | — | 1.5 s | — | 4.4 s |
| `project()` | 11 ms | 6 ms | 163 ms | 69–85 ms | 1,146 ms | 350–395 ms |
| `write_tables`, first | 25 ms | 14 ms | 277 ms | 137–216 ms | 1,005 ms | 364 ms |
| `write_tables`, +1 event | 27 ms | 3 ms | 251 ms | 20–29 ms | 1,099 ms | 60 ms |
| `project` + `write_tables`, +1 | 42 ms | 14 ms | 436 ms | 95–120 ms | 2,340 ms | 455 ms |
| reload | 13 ms | 17 ms | 133 ms | 136 ms | 374 ms | 407 ms |

Ranges are runs on a laptop shared with other work. The brief's targets: appending
10,000 events under 2 s is met by `append_many` and by `append` on an idle machine;
`project()` + `write_tables` at 10,000 under 100 ms is met on an idle machine, at
the edge of a garbage collection (10 to 15 ms of it). At 30,000 events `project()`
is held by the ancestry masks below.

## Alternatives considered

- **Incremental fold of the projection** (apply only the new events to the last
  State). Not done: it needs `_document` free of side effects first and a
  property test proving it equals a full rebuild; the brief allows it only with
  that test.
- **Skip `order()` in `project()` when the input is already canonical** (the store
  hands its order). Verifying an order is canonical costs about what computing it
  does (about 9 ms at 10,000), and trusting a flag would put the caller in charge
  of an invariant of `core/`. Left as is.
- **Diff against the previous State's objects** (`==` in C, no encoding). A
  caller changing a State after writing it would make rows look unchanged; the
  digests cost about 13 ms at 10,000 events and cannot be fooled that way.
- **Smaller ancestry masks in the projection** (one bit per earlier event, about
  70 MB at 30,000 events). A compact reachability index is a larger change of the
  projection's core; left for a task of its own.

## Consequences

- A store keeps, per row, a 32-byte digest, and per valid event its seq,
  received time and a small mask: a few MB at 30,000 events.
- The tables keep their shape. Tables written by an earlier core get every row
  written once. An earlier core reading tables this one wrote finds one more
  meta key, so its `agatha verify` reports a difference and rewrites them.
- A write that fails (tables missing, or some of them dropped) makes them and
  writes every row once more.
- `append_many` is in the core; the node's sync and ingestion still append one
  event at a time and can adopt it in their own change.
- Measuring needs the bench on Postgres (`--database-url`); SQLite hides the
  round trips.
