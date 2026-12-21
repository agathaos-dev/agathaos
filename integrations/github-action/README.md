# agatha-gate GitHub Action

Evaluates a team's `merge` gates on a pull request, signs each
`gate.evaluated` with the team's CI node key and pushes it to the team log.
The job fails when a gate fails, and each violation is annotated on its file
and line. Specification: `docs/specs/05-scanner-rules-gates.md` ("GitHub
Action"). Decisions: 0091 (`gate eval --bin-dir` and `--indexes`) and 0092
(this Action).

Copyright (c) 2026 Luis Fuentes. Licensed under MIT; see `../LICENSE`.

## What it needs

- **A CI node key registered in the team.** It is made once with `agatha init
  --node n_ci --home <temporary dir>`. A person registers it with `agatha key
  register --node --for-node n_ci --public-key <key>` and signs with a passkey.
  The private key, the single line of `keys/n_ci.ed25519`, becomes a
  repository secret.
- **A merge gate that lists the key,** configured with `agatha gate configure
  --point merge --rule <version>... [--strict] --evaluator k_ci`.
- **A write deploy key of the log repository**, as a second secret.
- **A checkout of the pull request's repository with its whole history**
  (`fetch-depth: 0`). The node checks out base and head from it.
- **A checkout of agathaOS (`tools`).** Its `agatha` and `agatha-scan` run on
  Ubuntu with Python 3.12, uv, Node.js and Rust. The Action installs uv,
  Node.js and the Rust toolchain of `scanner/rust-toolchain.toml`.

## Inputs

| Input | Default | Meaning |
| --- | --- | --- |
| `node-key` | — | CI node private key (secret). Missing: notice, nothing evaluated. |
| `log-deploy-key` | — | SSH deploy key with write access to the log (secret). Missing: same. |
| `log-remote` | required | SSH URL of the log, e.g. `git@github.com:org/team-log.git`. |
| `person` | required | The person who registered the CI key. |
| `node` | `n_ci` | The CI node's name; its key id is `k_` + the name without `n_`. |
| `gates` | every merge gate | Gate ids or prefixes, space-separated. |
| `repo` | `github.com/<owner>/<name>` | The repository's slug in the log, lowercase. |
| `path` | workspace | The pull request's checkout. |
| `tools` | this Action's repository | The agathaOS checkout to build and run. |
| `setup` | none | Run in each temporary checkout before indexing, e.g. `uv sync --locked`. |
| `bin-dir` | none | Directory of each checkout first on PATH while indexing, e.g. `.venv/bin`. |
| `node-version` | `24.22.0` | Node.js for the SCIP indexers. |

Outputs: `result` (`passed`, `failed`, `skipped` or `error`) and `evaluations`
(the ids emitted).

## What it does

1. `check`: without both secrets, a notice and nothing else. A fork's pull
   request gets no secrets.
2. `plan`: the pull request's head, and as the base its merge base with the
   base branch's commit. Only violations its own commits add count.
3. It builds `agatha-scan` and installs the pinned indexers and `agatha`.
   Each is cached.
4. `run`:
   1. a temporary node home with the key (`agatha init --key-file -`);
   2. `agatha team join` over SSH;
   3. for each merge gate, `agatha gate eval --pr N --base <merge base>
      --head <head> --json`, with `setup`, `bin-dir` and an index directory
      cached by commit;
   4. `agatha sync`;
   5. the job summary and the annotations.

   A strict gate that does not list the key is skipped with a notice.

## Security

Read `docs/dogfood/risks.md`, R3, before using it.

- **On `pull_request`.** A branch of the repository runs its own workflow
  file with the secrets. Whoever can push a branch can read the CI key and
  forge evaluations the gate trusts.
- **What the Action limits.**
  - The secrets go only to `agatha init` (stdin) and to the log's pull and
    push. The deploy key file exists only meanwhile.
  - Every process it starts, the setup and the indexers among them (they run
    the pull request's code paths), gets an environment without the secrets,
    `GITHUB_TOKEN` and `ACTIONS_*`.
  - Scripts read inputs from the environment, never from `${{ }}`.
  - The node key is on disk in the temporary node home while the gate is
    evaluated, and the home is removed afterwards.
- **Hosts.** GitHub's ed25519 host key is pinned (from
  `https://api.github.com/meta`, checked 2026-10-24).

## Example

A repository of your own runs the Action from the public repository
`agathaos-dev/agathaos`, pinned to a release or commit. `tools` defaults to the
checkout GitHub makes of that repository, so the same `<ref>` builds `agatha`
and `agatha-scan`:

```yaml
on: pull_request
jobs:
  gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@<sha> # v7.0.1
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: agathaos-dev/agathaos/integrations/github-action@<ref>
        with:
          node-key: ${{ secrets.AGATHA_CI_NODE_KEY }}
          log-deploy-key: ${{ secrets.AGATHA_LOG_DEPLOY_KEY }}
          log-remote: git@github.com:<owner>/<log>.git
          person: p_<name>
```

## Tests

`tests/test_github_action.py`, without GitHub. A team with a bare git log
remote, the workspace's `agatha` command line and `node/tests/fake_scan.py`
run `agatha_gate.py` end to end. `action.yml` and the workflow are checked as
text. `node/tests/test_gate_scanner.py` runs `--bin-dir` with the real scanner.
