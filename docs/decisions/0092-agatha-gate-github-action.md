# 0092. The agatha-gate GitHub Action: merge gates on pull requests, signed by the CI node

- Status: Accepted
- Proposed to the maintainer in Agatha: the trust model, decision
  `sha256:7a5a387d32d5bb924e317256c6f9fba550e2163eb469bdbfdeb44464e7dba3a3`
  (its recommended alternative is implemented)
- Date: 2026-10-24
- Source: Agatha session on task "GitHub Action and rules on agathaOS;
  phase 5 report"
  (`sha256:72c0d987038025f930d70dcb4640feac5dadf2504defae602d6eb7d153a57877`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR

## Context

Phase 5 acceptance criterion 5: "The GitHub Action blocks a PR that violates a
signed rule." Spec 05 describes the Action in one paragraph. Task 5 built what it
runs:

- `agatha gate eval`, with temporary worktrees and a setup command (decision
  0084);
- the CI node, whose key is made with `agatha init --node n_ci` and kept as a
  secret (decision 0087).

The plan chose a deploy key of `example-org/agatha-log` for the Action's
writes. agathaOS is private, on GitHub's Free plan, so a check cannot be made
required on it.

Versions checked on 2026-10-24: `actions/checkout` v7.0.1, `actions/cache`
v6.1.0 (and its `restore` and `save` actions), `actions/setup-node` v7.1.0,
`astral-sh/setup-uv` v10.3.1. They are pinned by the commit SHA of their tags.
The workflow commands used: annotations with `file`, `line` and `title`,
escaped as `@actions/core` escapes them; `GITHUB_STEP_SUMMARY`;
`GITHUB_OUTPUT`. GitHub shows 10 error annotations per step.

## Decision

- **A composite action**, `integrations/github-action/action.yml` (MIT), and
  one script, `agatha_gate.py`, standard library only.
  - `check`: without both secrets (`node-key`, `log-deploy-key`), the Action
    prints a notice and does nothing else; the job passes. That is also what
    a pull request from a fork gets, since it gets no secrets.
  - `plan`: reads the pull request from the event, and writes its head and,
    as the base, the merge base of the event's base commit and the head.
  - `run`, in this order:
    1. makes a temporary node home: `agatha init --node n_ci --key-file -`,
       with the key on stdin;
    2. joins the log over SSH (`agatha team join`), with the deploy key in a
       0600 file and GitHub's published ed25519 host key, strict host
       checking and no prompts;
    3. reads the gates from `agatha state` and evaluates each `merge` gate, or
       the `gates` input, with `agatha gate eval --json`;
    4. pushes with `agatha sync`, and reports;
    5. removes the home.

    A strict gate that does not list the CI key is skipped with a notice: it
    would reject the evaluation. An unregistered or revoked CI key, or no
    `pull_request` event, is an error or a notice before any evaluation.
- **Only the commits the pull request adds count.** The base is the merge
  base, not `pull_request.base.sha`. The base branch may have moved on after
  the branch was cut, and a violation fixed there would otherwise count
  against the pull request. The evaluated commit is the head, not GitHub's
  merge commit: the merge ref moves, so its commit could not be re-evaluated
  later (spec question 0026, item 2).
- **Reports.**
  - Failure: the job fails when a gate fails, cannot be evaluated, or its
    evaluation cannot be pushed.
  - Annotations: one error annotation per violation, on its file and line at
    head (task 3's `file` anchor). From the tenth on, one annotation says how many
    more there are.
  - Job summary: a table of gates (result, number of violations, evaluation
    id), every violation, and the dispute signals raised.
  - Outputs: `result` and `evaluations`.
- **Secrets reach only what uses them.** The node key goes to `agatha init`
  on stdin. The deploy key exists on disk only while `team join` and `sync`
  run. Every process the script starts gets an environment without the two
  secrets, `GITHUB_TOKEN` and `ACTIONS_*`: the setup command and the indexers
  run the pull request's code paths (task 2 and task 5 notes). Scripts in
  `action.yml` and the workflow read inputs from the environment, never from
  `${{ }}` inside `run:`. The node key is still on disk in the node home while
  `gate eval` runs, because the node signs there.
- **Tools from the base commit** (agathaOS's workflow). The workflow checks out:
  - the pull request's head, with its whole history, at the workspace root;
  - the base commit into `.agatha-tools`, whose `integrations/github-action`
    it runs.

  `agatha`, from `uv sync --locked --no-dev --package agathaos`, and
  `agatha-scan`, from `cargo build --release --locked`, come from that base
  checkout. So reviewed code evaluates the pull request, and a node on
  the maintainer's runtime (`main`) reproduces the same `scanner_version`. When the
  base has no Action yet, the workflow says so and passes.
- **Caches** (`actions/cache` v6.1.0, the `restore` and `save` actions):
  - the `agatha-scan` binary, keyed by a hash of the scanner's sources;
  - the indexers, keyed by `indexers.lock`;
  - the indexes, kept by `gate eval --indexes` (decision 0091). Their key is:
    - a hash of the scanner's sources, the setup command, `bin-dir`, the Node
      version and `python3 --version`;
    - then the base and head.

    The restore key ends at the base, so a new push to the pull request
    reuses the base's index. Indexes are saved when the gate fails too, and
    only the base's and head's are kept. The plain `actions/cache` saves only
    when the job succeeds.
- **agathaOS's workflow**, `.github/workflows/agatha-gate.yml`:
  - runs on `pull_request`, with `permissions: contents: read`, one run per
    pull request (`cancel-in-progress`), and a 30-minute timeout;
  - reads the secrets `AGATHA_CI_NODE_KEY` and `AGATHA_LOG_DEPLOY_KEY`;
  - writes to the log remote `git@github.com:example-org/agatha-log.git`, as
    person `p_example` and node `n_ci`;
  - indexes with setup `uv sync --locked --no-dev --all-packages` and
    `bin-dir: .venv/bin`.

## Alternatives considered

- **`pull_request_target` with two jobs** (index without secrets, sign in a
  job that runs no pull request code). This is the alternative of the trust
  decision proposed to the maintainer. It needs `gate eval` to take indexes or an
  evaluation made elsewhere, and still signs what was computed while the pull
  request's code ran.
- **Evaluate GitHub's merge commit.** It is what would land, but its id is not
  stable, and nobody could re-run the evaluation later.
- **`pull_request.base.sha` as the base.** Simpler, but a pull request would
  be blamed for violations that its base branch fixed after it branched.
- **The tools of the pull request's head.** A pull request could not be
  evaluated by code that is not reviewed yet, and its `scanner_version` would
  differ from the maintainer's runtime. A change to the Action itself is exercised on
  the next pull request after it merges, or by a pull request that targets
  its branch.
- **A Check Run through the Checks API** instead of the job's status and
  annotations. It needs `checks: write` and more code, and gives nothing more
  here.

## Consequences

- Criterion 5 is demonstrated on a real pull request once the maintainer signs the key,
  the rules and the gate, and the secrets exist.
  `tests/test_github_action.py` checks it without GitHub: a team, a bare log
  remote, the real `agatha` command line and the fake scanner.
- On the Free plan the check fails but does not block the merge button.
- Whoever can push a branch to agathaOS can read the secrets through the
  workflow file of that branch.
