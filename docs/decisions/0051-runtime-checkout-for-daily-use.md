# 0051. Daily Agatha runs from a separate clone pinned to `main`

- Status: Accepted
- Date: 2026-10-22
- Source: Agatha task "Runtime checkout: run serve, CLI and hooks from a separate checkout pinned to main" (`sha256:149cc0a8…`), from the dogfooding coordinator session; for review in the PR

## Context

Since the dogfood setup (`docs/dogfood/setup.md`), `agatha serve`, the CLI,
the Claude Code hooks, the MCP server and the git `prepare-commit-msg` hook all
run `~/PythonProjects/agathaOS/.venv`. `uv sync` installs the workspace
packages as editable, so that environment runs whatever branch the development
folder has checked out. Agent sessions check out branches there. With
`phase4/inbox-api` checked out, `agatha verify` failed against the `serve`
started from `main`, and the CLI, the hooks and the passkey signing page ran
unreviewed branch code. The signing page builds the drafts Luis signs with
Touch ID, the only way person events enter the log (invariant 4).

`serve` finds the web app at `web/dist` relative to its own source file
(`WORKSPACE_WEB`), so it needs a checkout with a built web app, not only an
installed package. The app creates and removes git worktrees of the development
repository for agent sessions; all worktrees share `.git/hooks`, the branches
and the stash.

## Decision

The tool Luis uses every day runs from `~/.agatha/runtime`, a separate
`git clone` of `agathaos-dev/agathaos` with HEAD detached at an `origin/main`
commit and no local branches, its own `uv sync --frozen` environment and its
own `web/dist`. Nobody develops there. It moves only by the update procedure
in `docs/dogfood/runtime.md`: fetch, detach at the new `origin/main`,
`uv sync --frozen`, rebuild the web app, restart `serve`, `agatha verify`
(with `--repair` once if only the projection changed).

`serve` and the CLI move now. The Claude Code hooks, the MCP server and the git
hook move after the per-developer hooks PR merges, by reinstalling them with
the runtime's `agatha hooks install`.

## Alternatives considered

- A `git worktree` of the development repository on `main`: shares the git
  hooks, branches and stash with every agent worktree, and a branch can be
  checked out in only one worktree.
- `uv tool install` from a git commit: a non-editable install has no
  `web/dist` next to its source, so `serve` would need `--web-dir` and a
  separately built web app, and two artifacts to keep at the same commit.
- Keeping the development folder on `main` by convention: agent sessions
  already broke it once; nothing enforces it.
- A launchd service for `serve`: still optional (setup.md); orthogonal to which
  code runs.

## Consequences

- Merging into `main` no longer changes Luis's tool; updating it is an explicit
  step, and `verify` runs after each update.
- Two checkouts and two environments on the machine (about one more `uv sync`
  and web build per update).
- Until the hooks step is done, the hooks and the MCP server still run the
  development folder, which must stay on `main`.
- Open: the CLI could warn when its projection version differs from the
  running `serve`'s (follow-up idea in `docs/dogfood/runtime.md`).
