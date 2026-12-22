# 0204. Check invalid events again after an upgrade

- Status: Accepted
- Date: 2026-11-26
- Source: the maintainer, after app.acme.example showed 37 of tm_globex's 62 tasks. Asked
  in the session, choice "re-check invalid".

## Context

The hosted server for Acme ran a core from 2026-11-06 while the maintainer's node ran a
newer one. The server stored 4 events its older catalog rejected
(`data_field_missing`) as invalid. Every event after them waited on them as a
parent, so 370 events stayed pending after the server was upgraded: an upgrade
never changed a stored verdict, because the store's triggers let only a pending
row change status, once. Both nodes had the same last event and computed
different states (8330 against 8700 events). `agatha verify` saw it ("invalid in
the store, valid when rebuilt") and had no way to fix it.

## Decision

`LogStore.recheck_invalid()` checks every invalid row again with the node's
current rules. A row they accept turns valid (or pending while a parent is not
valid) and resolves the pending rows waiting on it; a row they still reject keeps
its first reason, and a `duplicate_id` is never checked again. The triggers
(SQLite and Postgres) allow one more change: invalid to valid or pending. A valid
row still never changes, and the stored bytes never do.

It runs on each team's first round of an `agatha serve` process (an upgrade
restarts it; only a new core can change a verdict) and from
`agatha verify --repair`, before its checks.

## Alternatives considered

- Rebuild the store into a new table under the current rules and swap it in,
  keeping "status changes once": more code, a full copy of the events on every
  repair, and the same outcome.
- Rebuild the hosted database by hand from the log: fixes one server once and
  needs a backup and a shell on the host each time.
- Recording the core version per row and checking only older rows: invalid rows
  are few, so checking all of them once per process costs less than the column.

## Consequences

An upgrade heals a node that rejected events a newer catalog accepts, with no
manual step. "Invalid events are stored and listed, never deleted or rewritten"
(SPEC section 8) still holds: the event stays, only its verdict follows the
rules the node runs. An invalid row whose parents are not valid becomes pending,
as it would have on arrival with these rules.
