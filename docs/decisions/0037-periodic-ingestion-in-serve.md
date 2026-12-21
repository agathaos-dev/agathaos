# 0037. `agatha serve` ingests linked repositories every five minutes

- Status: Accepted
- Date: 2026-10-22
- Source: dogfood Block A worker session, from the plan approved by Luis Fuentes; for review in the PR

## Context

Tasks move to `in_review`, `done` and `deployed` only through
`delivery.observed` events (spec question 0004, item 9). Until now they came
from manual `agatha ingest git` and `agatha ingest ci` runs (decision 0033).
During dogfooding nobody should have to remember those commands. `serve`
already ran a sync thread every 60 seconds. Ingestion is idempotent
(cursors, ETags and the (type, kind, repo, ref) check), so repeated runs are
safe. GitHub's REST API allows 5,000 requests per hour with a token; the
conditional requests that answer 304 do not count against it.

## Decision

- The `serve` background thread runs ingestion at start and then every
  `--ingest-interval` seconds (default 300; 0 disables it), before the minute's
  sync, in the same thread, so ingestion and sync never write the store at the
  same time and new facts are pushed at once.
- One run, per team whose node key is registered and that has linked
  repositories: retry deferred trailers, then for each linked repository
  `ingest git` (local commits and, for GitHub, PRs) and `ingest ci`. The token
  comes from `GITHUB_TOKEN` or `gh auth token`, as for the CLI.
- A repository that fails (no link file, git, API or network error) is logged
  and skipped; the other repositories and teams still run, and no failure stops
  the loop (sync included).

## Alternatives considered

- A launchd/cron job calling `agatha ingest`: one more thing to install, and it
  races with `serve` on the store.
- GitHub webhooks: need a public endpoint; they belong to the hosted server
  (phase 7).
- A separate ingestion thread: concurrent writers on one SQLite store and
  pushes of half-ingested runs.

## Consequences

- With `serve` running, a merged PR closes its task within about five minutes.
- Each run reads every linked repository's PR and run listings; with ETags the
  unchanged ones cost nothing against the rate limit.
- Ingestion errors appear only in the `serve` log; phase 4's inbox could surface
  them as signals.
