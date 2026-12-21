# 0057. Dogfood metrics: computed in core from the State and event clocks, printed by `agatha metrics`

- Status: Accepted
- Date: 2026-10-23
- Source: Agatha task "Dogfood metrics script and week 1 review (2026-10-29)"
  (`sha256:ca425a38…`), session `sha256:f4c2d968…`; phase 3 dogfood checkpoint
  in `docs/PHASES.md`. A technical choice within invariant 1, not an
  architecture change: no event format, State or projection change, so no
  Agatha decision was proposed.

## Context

The phase 3 dogfood checkpoint asks for sessions recorded per day, the share of
commits carrying the `Agatha-Session` trailer and the cases where context was
missing; phase 4 adds decisions per week and the time from proposal to
signature. Since 2026-10-22 this repository is tracked by its own team
(`tm_example`), and the two-week review needs these numbers per day.

Invariant 1 allows only `core/` to compute state. The State keeps each task's
PRs (repo, number, state, merge commit) but not the commits of a PR, and keeps
no PR that links no task. Ingestion emits `delivery.observed(commit)` only for
commits with the trailer, and lists every commit of a PR as anchors of its
`pr_opened` / `pr_merged` events, so the denominator of "% commits with the
trailer" exists only in delivery events. GitHub squash commits on `main` carry
no trailer (seen on PR #13 on 2026-10-22).

Some cases are not in the log at all: an agent that lacked context but did not
raise a signal, a manual step (a trailer added with `AGATHA_SESSION`, a session
started from the CLI because the MCP tool failed), and hook failures, which
`agatha hook` writes to `$AGATHA_HOME/hooks.log` so it never blocks the agent.

## Decision

- **`agatha_core.metrics`** (pure, in the purity test's list) computes
  `Metrics` from the valid events: it cuts the log at the end of the last day
  of the window (canonical order never goes back in `clock.ms`, so the cut is a
  prefix), projects it with `project`, and reads entity states from that
  State only: tasks done (with the day of their last PR merge or close-gate
  evaluation), sessions and their tool, decisions and their first transition,
  signals and their handling, events rejected by authority (not counted). From
  the events it reads clocks and the delivery facts the State does not keep:
  each PR's commits as last observed (the merge commit apart), which commits
  were delivered with a trailer, and which PRs were first seen before any
  session existed (history imported when the team was created; reported apart
  and left out of the percentages). Days are `(clock.ms + offset) // 86400000`;
  the caller gives the UTC offset. No calendar, clock or environment in core.
- **`agatha metrics [--from DATE] [--to DATE] [--format md|json]
  [--utc-offset=±HH:MM] [--notes FILE]`** in the node adds what only the node
  has: `agatha verify` (read-only), the count of failures per day in
  `hooks.log` (header lines only, never their text), and entries of a notes
  file (`docs/dogfood/notes.md` by default): `- YYYY-MM-DD missing-context: …`
  and `- YYYY-MM-DD manual-step task:<id prefix>: …`, of which it reads the
  date, the kind and the task references. "Tasks done without a manual step"
  are tasks done in the window with no `manual-step` entry naming them. The
  default `--to` is today and the default offset this machine's.
- Definitions: a PR's commits count on the day it merged, as merged; its merge
  (squash) commit counts apart; commits with the trailer never seen in a PR,
  and those dropped from a PR by a rebase or force-push, count apart; a closed
  PR delivers nothing.

## Alternatives considered

- **Add `prs` (with their commits) to the State, projection version 3.** The
  metrics would then read only the State. Rejected for now: it changes the
  State document for a reporting need, forces every node to rebuild its stored
  projection, and the Board (phase 6) may want another PR shape. Worth
  revisiting with phase 6.
- **Compute in the node from `agatha state` and the events.** Rejected:
  aggregating PR deliveries outside core is the kind of second computation
  invariant 1 forbids, even if it is "only" reporting.
- **A script outside the CLI.** Rejected: it would import core's internals
  anyway, would not be tested with the rest, and Luis runs `agatha` daily.
- **Count every commit pushed** (walk git for commits without the trailer).
  Rejected: commits without the trailer are not in the log by design (they link
  nothing); PR commit anchors already give the denominator that matters.

## Consequences

- One command gives the dogfood numbers per day and in total; `--format json`
  is stable input for `docs/dogfood/week-N.md` and the final report.
- Manual steps and missing context depend on people and agents writing them in
  the notes file; the log cannot show them.
- "Done" days use ingestion time (the clock of `pr_merged`), not GitHub's
  merge time, which is not in the log.
- A commit whose trailer names a session the node does not know yet is
  deferred by ingestion and counts as without the trailer until it is emitted.
