# 0050. CI installs pnpm with npm and caches the store with `actions/cache`

- Status: Accepted
- Date: 2026-10-22
- Source: the maintainer, resolution 11 of 2026-10-22; for review in the PR

## Context

Decision 0023 pinned pnpm 12.14.0 in `web/package.json` (`packageManager`) and
the `web` job installed it with `pnpm/action-setup`, a third-party action pinned
by SHA. Its self-installer took 3 to 7 minutes on the runs of PRs #9 and #10;
on recent runs the step takes about five seconds, so the speed is no longer the
reason. pnpm 12 is a native binary that corepack cannot run (decision 0023), and
`web/README.md` already tells developers to install it with
`npm install -g pnpm@12.14.0`; CI should install it the same way.

`actions/setup-node` v7.1.0 (checked 2026-10-22) with `cache: pnpm` needs pnpm
on `PATH` when it runs; its documentation puts `pnpm/action-setup` before it.
Its advanced-usage page describes the other route: turn off its package-manager
cache and restore the store with `actions/cache`, with the store path taken
from `pnpm store path --silent`. `actions/cache` v6.1.0 runs on
node24 and saves in its post step only when the job succeeded.

## Decision

In the `web` job, after `actions/setup-node`, run `npm install -g pnpm@12.14.0`.
`setup-node` gets `package-manager-cache: false` and no `cache`. The pnpm store
is cached with `actions/cache` (v6.1.0, pinned by SHA), keyed on the runner OS
and architecture and `hashFiles('web/pnpm-lock.yaml')`, with the same prefix as
`restore-keys`. `pnpm install --frozen-lockfile`, the e2e passkey test and the
timeouts are unchanged.

`tests/test_ci_workflow.py` reads `ci.yml` and `web/package.json` and fails if
the pnpm version CI installs differs from `packageManager`, if pnpm is installed
before `setup-node` or after its first use, if `pnpm/action-setup` or
`cache: pnpm` come back, or if any action is not pinned by commit SHA.

This supersedes the `pnpm/action-setup` part of decision 0023. The rest of 0023
stands: pnpm 12.14.0 in `packageManager`, and actions pinned by commit SHA.

## Alternatives considered

- Keep `pnpm/action-setup`: it works today, but it is one more third-party action
  to review and re-pin on every release, for a version that `npm install -g`
  installs just as well.
- Install pnpm with npm before `setup-node` and keep `cache: pnpm`: smallest
  diff, but pnpm would be installed under the runner image's preinstalled Node
  instead of the Node from `web/.nvmrc`, and the order differs from what the maintainer
  resolved.
- Do not cache the store: simplest, but every run downloads every package again.
- corepack: cannot run pnpm 12 (decision 0023).

## Consequences

- A pnpm upgrade changes two places, `packageManager` and the `npm install -g`
  line in `ci.yml`; the test fails if only one changes.
- The third-party action is replaced by `actions/cache`, which is GitHub's own;
  the number of pinned actions does not change.
- The first run after a lockfile change restores the previous store by prefix
  and saves a new one; a run that fails does not save.
- npm 11.19.0 (Node 24.21.0 on the runner, 2026-10-22) warns that pnpm's install
  scripts (`preinstall` and `postinstall`: `node install.js`) are not covered by
  `allowScripts`; the install works. If a later npm blocks them, add
  `--allow-scripts=pnpm` after the package name; the test still accepts it.
