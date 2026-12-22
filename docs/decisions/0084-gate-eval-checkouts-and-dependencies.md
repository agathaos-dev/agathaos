# 0084. `agatha gate eval`: base and head in temporary worktrees, dependencies by a setup command

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "Gates in the node: gate eval, reverify, rule
  define, gate configure"
  (`sha256:f672f0eb64914e79a3f870ece0d27fcb7973f5144783249bda47d56b7f9ad424`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR

## Context

Spec 05 lists the node's steps to evaluate a gate: rules in force from the
projection, `agatha-scan eval` for the structural rules, `agatha_core.rules`
for the evidence rules, then `gate.evaluated`. Signed decision 476817b5
(record 0076) makes `agatha-scan index` index a checkout in place: HEAD at
the commit, tracked files unmodified, no untracked files, and third-party
imports resolved from the installed environment. So the node must prepare one
clean checkout per commit. A developer's checkout is usually at another
commit, or has untracked files.

## Decision

- **Command.** `agatha gate eval --gate G (--pr N | --task T) [--repo R]
  [--path DIR] [--head REV] [--base REV] [--scanner BIN] [--setup CMD]
  [--dry-run] [--json]`. `--path` is the code checkout, by default the
  current repository. `--repo` names the anchors' repository; by default it
  is the linked repository at `--path`. `--head` defaults to HEAD of `--path`.
  Short revisions are resolved there; a commit missing there is an error
  ("fetch it first"). The node never fetches.
- **Checkouts.** The node adds a detached worktree per commit with `git
  worktree add --detach` in a temporary directory, outside the checkout. The
  indexes go to another temporary directory, as `<dir>/<commit>`, the layout
  of `eval --index` (record 0079). Worktrees and indexes are removed
  afterwards, on failure too, followed by `git worktree prune`. No index is
  cached: a re-evaluation indexes again.
- **Dependencies.** `--setup CMD` runs `sh -c CMD` in each worktree before
  indexing, for example `uv sync --locked`. A failing setup fails the
  evaluation. The setup must leave no untracked files that are not ignored,
  or `index` refuses the checkout. Without `--setup`, nothing is installed:
  - Python imports resolve with the `python3` on the node's PATH. Under `uv
    run agatha ...`, that is the project's virtualenv.
  - TypeScript resolves `node_modules` inside the worktree, which is empty
    without a setup.

  Spec question 0021 explains why this environment is part of what makes
  `index_hash`.
- **Base.** `--base` is optional. Without it every violation at head counts,
  and the node says so. A `merge` gate should pass the PR's base (the Action
  does). For `close` and `deploy` the node reads no base: the code they ship
  is checked as a whole (spec question 0022, item 3).
- **Emission.** The node emits `gate.evaluated` as its `system` actor with
  `source: gate`:
  - `index_hash` and `scanner_version` come from `eval`;
  - `rule_versions`, `result` and `violations` come from
    `agatha_core.rules.evaluate`.

  On a strict gate, a node whose key is not among the `evaluators` prints the
  result and emits nothing: the projection would reject the event
  (`untrusted_evaluator`), and an invalid event stays in the log for good.
  When a valid evaluation of the same inputs had another result, the node says
  that the new one disputes it. After emitting, the node raises the signals of
  open disputes (record 0086).
- **Exit codes.** 0 when the gate passes; 1 when it fails, when the scanner or
  setup fails, or when the node may not emit; 2 for usage errors.
  `--dry-run --json` prints the data without emitting.

## Alternatives considered

- **Index the developer's checkout when it is clean and at head.** It is
  faster, but its ignored files (`node_modules`, `.venv`) differ from a fresh
  checkout's. Index hashes would then differ between the developer and the
  CI, so a dispute could not be found.
- **Install dependencies automatically from lockfiles** (uv, pnpm). The
  repositories' toolchains vary; one command given by the caller covers them
  without the node guessing. Spec question 0021, item 3, is still open.
- **A persistent index cache keyed by commit.** The environment also changes
  the index, so a cached index could hide a difference that a re-run would
  show. The Action (task 7) caches by commit and lock hash with `actions/cache`.

## Consequences

- `agatha gate eval` from a laptop and from CI index the same tree. The same
  environment gives the same `index_hash` (test_gate_scanner.py runs the real
  scanner).
- Evaluating agathaOS indexes about 160 documents per commit, roughly 7 s each.
