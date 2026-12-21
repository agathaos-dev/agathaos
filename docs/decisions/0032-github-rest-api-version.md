# 0032. GitHub REST API version 2022-11-28 for ingestion

- Status: Accepted
- Date: 2026-10-22
- Source: phase 2 worker session (MVP run authorized by Luis Fuentes); listed in the phase 2 report for review

## Context

Ingestion reads pull requests, their commits and Actions workflow runs. Checked on
2026-10-22 in the GitHub docs ("API Versions") and in the OpenAPI descriptions of
`github/rest-api-description` (commit 755ee33, 2026-10-18):

- Supported versions: `2026-03-10` and `2022-11-28` (end of support 2028-03-10);
  without `X-GitHub-Api-Version` the API answers as `2022-11-28`.
- `2026-03-10` removes `merge_commit_sha` from every pull request payload and
  documents no replacement. The projection needs the merge commit
  (`delivery.observed(pr_merged).merge_commit`) to compute `deployed`.
- In `2022-11-28`, `GET /repos/{owner}/{repo}/pulls` returns `merge_commit_sha`
  ("If merged via a squash, merge_commit_sha represents the SHA of the squashed
  commit on the base branch").

## Decision

The GitHub client sends `X-GitHub-Api-Version: 2022-11-28` and
`Accept: application/vnd.github+json`. Recorded fixtures under
`tests/fixtures/github/` follow the 2022-11-28 schemas and examples, with their
source noted in the fixture README.

## Alternatives considered

- `2026-03-10` plus the issue `merged` event (`commit_id`) for the merge commit:
  the docs describe that field as "the SHA1 of the HEAD commit that was merged",
  which is ambiguous for squash and rebase merges, and it costs one request per PR.
- Local git only (find the merge commit on the base branch): fails for squash
  merges and for nodes without a checkout (CI).

## Consequences

Before 2028-03-10 ingestion must move to a newer version and another source for
the merge commit. The version is one constant in `agatha_node.github`.
