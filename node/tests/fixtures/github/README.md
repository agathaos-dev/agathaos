# GitHub REST API fixtures

Tests never call the live API (CLAUDE.md). These fixtures follow GitHub REST API
version **2022-11-28** (`X-GitHub-Api-Version`, docs/decisions/0032), as
documented on 2026-10-22:

- List pull requests: https://docs.github.com/rest/pulls/pulls#list-pull-requests
- List commits on a pull request: https://docs.github.com/rest/pulls/pulls#list-commits-on-a-pull-request
- List reviews for a pull request: https://docs.github.com/rest/pulls/reviews#list-reviews-for-a-pull-request
  (added 2026-10-27: "The list of reviews returns in chronological order"; a review
  has `id`, `user` (nullable), `state`, `commit_id` (null when the commit no longer
  exists) and an optional `submitted_at`)
- List workflow runs for a repository: https://docs.github.com/rest/actions/workflow-runs#list-workflow-runs-for-a-repository
- Pagination (`Link` header) and conditional requests (`ETag`, `If-None-Match`, 304):
  https://docs.github.com/rest/using-the-rest-api/using-pagination-in-the-rest-api and
  https://docs.github.com/rest/using-the-rest-api/best-practices-for-using-the-rest-api

## `docs-examples/`

Copied verbatim from the OpenAPI description `descriptions/api.github.com/api.github.com.2022-11-28.json`
of https://github.com/github/rest-api-description at commit
`755ee33b4a81d51f6f07a902cce26cbec3b822f2` (2026-10-18, MIT License, Copyright (c)
2020 GitHub): `components.examples` `pull-request-simple-items`, `commit-items` and
`workflow-run-paginated`, and, from the same file and commit,
`pull-request-review-items` (added 2026-10-27). Tests parse them to check the
client and ingestion accept complete documented objects.

## Cassettes

`two_repos_before.json` and `two_repos_after.json` are recorded interactions:
`{"request": {"method", "path", "page"?}, "response": {"status", "headers", "body"}}`.
Bodies have the shape of the documented examples, trimmed to the identifying fields
and those ingestion reads (nested `repo` objects, `_links`, labels and the many
`*_url` fields are dropped). SHAs are fixed hex strings. `{{session}}` is
replaced at load time with the id of a session the test creates, because session
ids depend on the test's log.

The fixture transport (`node/tests/nodekit.py`, `Cassette`) matches method, path
and `page`, and answers 304 when `If-None-Match` equals the recorded `etag`, as
GitHub does for conditional requests. For a workflow runs listing with
`created=>=DATE`, it returns only the runs whose `created_at` is at or after
`DATE`, as the documented `created` parameter does. A listing by commit
(`head_sha`, "Only returns workflow runs that are associated with the specified
head_sha") is answered only by an interaction whose `request.params.head_sha` is
that commit. An unexpected request fails the test.

Scenario: team repos `github.com/acme/api` and `github.com/acme/web`.

| | acme/api | acme/web |
| --- | --- | --- |
| before | PR #12 merged (commits `api-c1` with the trailer, `api-c2`); PR #13 open (no trailer); PR #11 closed unmerged (second page); run 30433642 success, run 30433643 in progress | PR #7 open (commit `web-c1` with the trailer, among other trailers) |
| after | listing unchanged (same ETag, so 304); run 30433643 completed with failure | PR #7 merged; run 30433700 success |

`closed_pr_before.json` and `closed_pr_after.json` (same conventions): acme/web
PR #8 open with one commit carrying the trailer, then closed without merge
(`state: closed`, `merged_at: null`). The second listing has another ETag; no
commits request is recorded for it, since ingestion emits `pr_closed` without
fetching commits.

`close_gate_merged.json`, `close_gate_ci_done.json` and `close_gate_rerun.json`
(same conventions, `node/tests/test_close_gates.py`): acme/api PR #21, one
commit carrying the trailer, merged with merge commit `9e8d7c6b…`. Its PR runs
(CI 41000001 and CLA 41000002) succeeded. The pulls listing is the same in all
three, with the same ETag.

| | runs |
| --- | --- |
| merged | CI 41000003 on the merge commit `in_progress`, conclusion `null` |
| ci_done | CI 41000003 completed with `{{merge_conclusion}}`; CI 41000004 on a later commit of `main`, created after it. By `head_sha` of the merge commit: 41000003, ETag `W/"runs-9e8d7c6-1"` |
| rerun | CI 41000003 attempt 2 `success`, its `created_at` unchanged, `run_started_at` later. By `head_sha`: that attempt, ETag `W/"runs-9e8d7c6-2"` |

A re-run keeps the run's `created_at`. Observed on 2026-10-26 on
`agathaos-dev/agathaos` with `gh api repos/agathaos-dev/agathaos/actions/runs/40312645855`
and `.../attempts/1`: attempt 2 and attempt 1 both have `created_at`
`2026-10-26T11:07:15Z`, and `run_started_at` is `11:10:02Z` and `11:07:15Z`.
So a listing with `created=>=` a later date does not return the re-run.

Listing by `head_sha` was checked the same day on `agathaos-dev/agathaos`.
`gh api -i "repos/agathaos-dev/agathaos/actions/runs?head_sha=75ba3a6b…"` returned
that commit's run 40310594935 with an `ETag`. The same request with
`If-None-Match` set to that ETag was answered `304 Not Modified`, and
`X-RateLimit-Remaining` stayed at 4943. The documentation says a `304` to an
authorized conditional request does not count against the primary rate limit
(best practices for using the REST API).

## Reviews

Since decision 0125, ingestion lists a PR's reviews when it first sees the PR
merged. Every cassette above that merges a PR answers that request with `[]`.
GitHub answered the same on 2026-10-27 for `agathaos-dev/agathaos` PRs #31, #36,
#45 and #51 (`gh api -i repos/agathaos-dev/agathaos/pulls/<n>/reviews`: `200 OK`,
body `[]`).

`reviews_merged.json` (`node/tests/test_report_changes.py`): acme/api PR #31,
merged at `2026-10-26T10:04:00Z`. It has one commit, `{{head}}`, carrying the
trailer `Agatha-Session: {{session}}` and changing two files, and is
squash-merged as `{{merge}}` on `{{base}}`. The SHAs are those of a clone the
test builds, from which ingestion reads the merge commit's files. One test sets
`{{merge}}` to a commit the clone does not have. Its reviews, oldest first:

- `CHANGES_REQUESTED` by `lu-dev`;
- `COMMENTED` with `user: null` (a deleted account) and `commit_id: null`;
- `APPROVED` by `lu-dev`;
- `PENDING` by `bo-dev`, without `submitted_at`.

The states follow the documented example (`APPROVED`) and the `state` example of
the schema (`CHANGES_REQUESTED`). The nullable `user` and `commit_id`, and the
optional `submitted_at`, follow the schema of `pull-request-review`.

## History from a date

`since_history.json` (`node/tests/test_ingest.py`, same conventions): acme/api
around `agatha ingest git|ci --since 2026-10-20`. Pulls, most recently updated
first, in one page:

- #40 open, updated `2026-10-24T09:00:00Z`;
- #39 merged at `2026-10-22T15:00:00Z`, one commit without a trailer, one
  `APPROVED` review by `lu-dev`;
- #38 merged at `2026-10-12T10:00:00Z` and updated `2026-10-21T08:00:00Z` (a
  later comment updates a closed PR);
- #37 closed without merge;
- #36 merged at `2026-10-10T10:00:00Z`, where a listing bounded by the date stops.

Runs: CI 50000002 on #39's merge commit, created `2026-10-22T15:01:00Z`, and
CI 50000001 on #38's, created `2026-10-12T10:01:00Z`. Commits and reviews of
#38 and #36 answer the regular ingestion, which lists every PR.

The runs listing takes `created=>=` a date or a UTC time. Checked on
2026-10-27 on `agathaos-dev/agathaos`: `gh api
"repos/agathaos-dev/agathaos/actions/runs?per_page=3&created=>=2026-10-27"` and the
same with `>=2026-10-27T00:00:00Z` both answered `total_count` 51.

## More than 1,000 runs

"List workflow runs for a repository" says, as of 2026-11-03: "This endpoint will
return up to 1,000 results for each search when using the following parameters:
actor, branch, check_suite_id, created, event, head_sha, status." A pilot's
repository showed it: ingestion and `agatha baseline` recorded exactly 1000 runs
since a date when there were many more.

`created` takes the search syntax's ranges (`A..B`, with an optional time
`THH:MM:SSZ`). The search syntax page does not say whether a range includes its
ends, so it was checked on 2026-11-03 on `agathaos-dev/agathaos`
(`gh api -X GET repos/agathaos-dev/agathaos/actions/runs -f created=<range>`):

| `created` | `total_count` |
| --- | --- |
| `2026-11-03T05:07:57Z..2026-11-03T05:07:57Z` | 2 (runs 41582080571 and 41582080620, both created at that second) |
| `2026-11-03T04:56:00Z..2026-11-03T05:07:57Z` | 5 (those two and the three runs created at `04:56:00Z`) |
| `2026-11-03T04:56:01Z..2026-11-03T05:07:56Z` | 0 |
| `2026-11-03T04:56:00Z..2026-11-03T04:56:00Z` | 3 |

So both ends are included, to the second. That repository has 812 runs, under the
cap, so the cap itself is taken from the documentation, not observed.

`RunsListing` (`node/tests/nodekit.py`) answers the runs listing from a list of
runs, built in the tests from the recorded run 50000002 of `since_history.json`:
newest first, `per_page`/`page` with a `Link` header, `created` as `>=A` or `A..B`
with both ends included, and at most `cap` runs (default 1000) when `created` is
given. Whether `total_count` is then the full count or the cap is not documented,
so the tests run both.
