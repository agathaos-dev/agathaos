# 0025. Own CLA check workflow

- Status: Accepted
- Date: 2026-10-21
- Source: phase 0 plan, approved by the maintainer

## Context

Phase 0 requires a CLA check on pull requests. CLA Assistant Lite (contributor-assistant/github-action) was archived in March 2026 and declares Node 20, which GitHub-hosted runners dropped on 2026-09-23. cla-assistant.io works but needs an OAuth grant on the organization and stores signatures with a third party.

## Decision

A stdlib-only Python check (`.github/cla/cla_check.py`) run by `.github/workflows/cla.yml` on `pull_request_target` and `issue_comment`. Authors sign by commenting a fixed phrase; signatures (login, account id, PR, comment, time, hash of CLA.md) are stored on an orphan `cla-signatures` branch; the result is the `cla` commit status. The owner and bots are allowlisted. The workflow never checks out pull request code.

## Alternatives considered

- cla-assistant.io: maintained and hosted, but external custody of signatures and an OAuth grant.
- Fork CLA Assistant Lite and move it to Node 24: works, but maintaining JavaScript without upstream.

## Consequences

`CLA.md` is a draft pending legal review; a corporate CLA is deferred. Both events run in the context of the default branch, so the workflow takes effect only once it is on `main`. The check is not a required status until branch protection is available (0021).
