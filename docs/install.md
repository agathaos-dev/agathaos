# Install Agatha

Agatha has no packaged release yet (no PyPI, no Homebrew). You install it from
a clone of `agathaos-dev/agathaos`, the runtime clone, which runs your
`agatha` CLI, `agatha serve`, the agent hooks and the MCP server.

## Prerequisites

- macOS or Linux, with `git`.
- Python 3.12 and [uv](https://docs.astral.sh/uv/) 0.13.4 or later
  (`uv --version`). uv installs Python 3.12 if it is missing.
- Node 24 and pnpm 12, to build the web app. If the corepack shim cannot run
  pnpm 12, use `npx -y pnpm@12.14.0` wherever this guide says `pnpm`.
- A passkey-capable authenticator: Touch ID or Windows Hello with the
  browser's passkey store, or a FIDO2 security key. People sign decisions
  with it.
- [`gh`](https://cli.github.com/) logged in (`gh auth status`), when a node
  ingests pull requests and CI runs from GitHub.
- The Rust toolchain, only to build the scanner (`scanner/`).

## Install

Clone it to `~/.agatha/runtime`, detached at a commit of `main`:

```bash
git clone https://github.com/agathaos-dev/agathaos.git ~/.agatha/runtime
```

```bash
git -C ~/.agatha/runtime checkout --detach origin/main && git -C ~/.agatha/runtime branch -D main
```

Install the Python workspace and build the web app:

```bash
cd ~/.agatha/runtime && uv sync --frozen
```

```bash
cd ~/.agatha/runtime/web && pnpm install --frozen-lockfile && pnpm build
```

Make a bare `agatha` in your shell the runtime's. In `~/.zshrc` (or your
shell's rc file):

```bash
alias agatha=~/.agatha/runtime/.venv/bin/agatha
```

Open a new shell and check:

```bash
agatha --version
```

`agatha serve` finds the web app in the runtime's `web/dist`, because
`uv sync` installs the workspace packages as editable; do not add
`--no-editable`.

Next: [start a new organization](quickstart/new-organization.md), or
[join a project as a developer](quickstart/second-developer.md).

## Why a separate clone

The signing page and the drafts it signs are where human authority enters the
log, so they must come from reviewed code. Nobody develops in the runtime
clone: no edits, branches, commits or agent sessions there. If you work on
Agatha itself, do it in another clone. Check that the runtime is untouched:

```bash
git -C ~/.agatha/runtime status --short --branch
```

It prints `## HEAD (no branch)` and nothing else.

## Update

```bash
git -C ~/.agatha/runtime fetch origin && git -C ~/.agatha/runtime checkout --detach origin/main
```

```bash
cd ~/.agatha/runtime && uv sync --frozen
```

```bash
cd ~/.agatha/runtime/web && pnpm install --frozen-lockfile && pnpm build
```

Restart `serve`: Ctrl-C in its terminal tab (it waits for a sync in progress),
then `agatha serve` again. Check the node:

```bash
agatha verify
```

It must print `... log files: ok` and exit 0. If the only problem is
`stored projection differs from the log` and the update changed the
projection, rewrite the projection tables once (the log is never touched) and
verify again:

```bash
agatha verify --repair
```

Any other problem is a bug: open an issue.

To go back to an earlier commit, use the same steps with
`checkout --detach <commit>` instead of `origin/main`.
