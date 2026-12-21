# 0091. `agatha gate eval`: each checkout's own environment first on PATH, and an index directory

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "GitHub Action and dogfood rules on agathaOS;
  phase 5 report"
  (`sha256:72c0d987038025f930d70dcb4640feac5dadf2504defae602d6eb7d153a57877`),
  phase 5 plan approved by Luis Fuentes on 2026-10-24; for review in its PR

## Context

Decision 0084 checks out base and head in temporary worktrees and runs an
optional setup command in each, for example `uv sync --locked`. scip-python
resolves Python imports with the `python3` on PATH. In agathaOS the packages
live under `core/src` and `node/src` and are installed editable by uv. An
import of `agatha_node` from `core/` resolves to the checkout's
`node/src/agatha_node` only with that checkout's own virtualenv. The setup
made that virtualenv, but nothing put it on PATH.

Measured on agathaOS at main dccc11d plus one commit that adds
`from agatha_node.gitcmd import git` to `core/src/agatha_core/rules.py`, with
`must_not_depend core/** -> node/**` and `layers [web/**, node/**, core/**]`:

| `python3` on PATH while indexing head | Result |
| --- | --- |
| the system's (pyenv 3.12.3) | passed, no violation |
| the development checkout's `.venv` (`uv run agatha ...`, as T5 documented) | passed, no violation |
| the indexed checkout's own `.venv`, after `uv sync --locked` in it | failed: `must_not_depend` and `layers`, `core/src/agatha_core/rules.py` line 233 -> `node/src/agatha_node/gitcmd.py` |

So, without this change, the gate on agathaOS passes a pull request that makes
`core` import `node`. The development venv's editable install points at
another directory, outside the indexed checkout.

Decision 0084 also left index caching to the Action. The node indexed every
commit again in a temporary directory, so the Action had nothing to cache.

## Decision

- **`--bin-dir DIR`** on `gate eval` and `gate reverify`. While the node
  indexes a checkout, the scanner runs with `<checkout>/DIR` first on PATH.
  DIR is relative to each temporary checkout, for example `.venv/bin` after
  `--setup "uv sync --locked"`. If DIR is not a directory there once the setup
  ran, the evaluation fails and says so. The node does not look for a venv by
  itself, as decision 0084 chose for dependencies.
- **`--indexes DIR`** on both commands. Each commit's index is kept at
  `DIR/<commit>`. An index already there (`index.scip` and `index.hash`) is
  used as is: that commit gets no checkout, no setup and no indexing, and the
  node says so. A directory without `index.hash` was interrupted, and is
  indexed again. The scanner writes each new index to a temporary directory
  first, then the node moves it into DIR. DIR's owner keys it by everything else
  that makes an index besides the commit: scanner, setup and environment (spec
  question 0021). The Action does (decision 0092).
- `agatha_node.scanner.run` takes the environment of the scanner process.

## Alternatives considered

- **Put `<checkout>/.venv/bin` first whenever it exists.** It is implicit, and
  ties the node to one tool's convention. An explicit option says the same for
  any tool: Poetry's or Hatch's venv, `node_modules/.bin`.
- **One shared virtualenv for base and head (`UV_PROJECT_ENVIRONMENT`).** The
  setups run one after the other, before indexing. The venv would end up
  pointing at the head's checkout, and the base would be indexed against the
  head's files.
- **A `python3` shim in the Action that picks `./.venv/bin/python3`.** It works
  only in CI. A developer re-verifying the CI's evaluation would get another
  `index_hash`, and no dispute could be found (criterion 3).
- **No index directory: re-index every time.** For agathaOS this is about 7 s
  of indexing plus the setup per commit, and the base is the same on every
  push to a pull request.

## Consequences

- To reproduce the agatha-gate Action's evaluation of agathaOS, a node passes
  the same `--setup "uv sync --locked --no-dev --all-packages"` and
  `--bin-dir .venv/bin` (`docs/dogfood/gates.md`).
- `node/tests/test_gate_scanner.py::test_workspace_packages_resolve_with_the_checkouts_own_environment`
  pins the finding with the real scanner: a workspace whose members are
  installed by a setup into the checkout's venv. Without `--bin-dir` the gate
  passes; with it, it fails.
- An index directory is trusted as it is. Whoever can write it can change
  evaluations. The Action's cache is scoped to the pull request's branch
  (GitHub's cache isolation), and that pull request can already change its own
  evaluation.
