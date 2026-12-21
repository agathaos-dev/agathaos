# 0189. Workflow runs since a date listed in windows under GitHub's 1,000-result cap

- Status: Accepted
- Date: 2026-11-03
- Source: Agatha task "ingest ci --since misses runs past GitHub's 1000-result cap
  on filtered run listings" (`sha256:a6aabcc3…`), session `sha256:f2f53f94…`.

## Context

`GitHubClient.runs` listed `GET /repos/{owner}/{repo}/actions/runs` with
`created=>=<since>` and followed the `Link` pages. GitHub documents that a search
filtered by actor, branch, check_suite_id, created, event, head_sha or status
returns at most 1,000 results. A pilot's server ingestion and `agatha baseline`
both recorded exactly 1000 runs since a date that had many more.

## Decision

When the first `created=>=since` listing reports a `total_count` of at least
1,000, the client lists the period from `since` to the newest run of that first
page again, as `created=A..B` windows. A window that reports at least 1,000 is
halved: `[A, M]` and `[M+1s, B]`. Both ends of a range are included and
`created_at` is to the second (checked on 2026-11-03, see
`node/tests/fixtures/github/README.md`), so the windows cover the period once,
with no gap and no overlap. Below the cap nothing changes: one listing, paged as
before.

## Alternatives considered

- **Windows from the start, of a fixed length (a day, a week).** Many requests for
  quiet repositories, and a busy window can still reach the cap.
- **Ending the period at the wall clock instead of the newest listed run.** It
  works the same way, but it needs a clock in the client and makes the tests
  depend on time.
- **Listing per workflow (`/actions/workflows/{id}/runs`).** The same cap applies
  to its filtered listings, and it adds one listing per workflow.

## Consequences

A run created after that newest run is not in these windows. The next cycle lists
it, since the cursor is at most that run's creation time. A single second with
1,000 runs or more cannot be split and is listed as it is (truncated). Ingestion
already sorts runs oldest first and skips evidence already in the log, so order
and dedup are unchanged.

`commit_runs` filters by `head_sha` and is under the same cap. One commit does
not get 1,000 workflow runs, so it is not split. The unfiltered listing (first
ingestion, no cursor) is not capped.
