# 0194. Progress view: completion, dates and indicators computed in core

- Status: Accepted
- Date: 2026-11-04
- Source: Agatha task "Progress page: initiatives by completion %, dates,
  drill-down to tasks, velocity and burn-up" (`sha256:8da26580…`). The maintainer asked for
  a page to report progress to Acme's people from the hosted web. Agatha decision
  `sha256:72a65a8a…` (proposed, not signed) asks whether the event format gets
  planned start and target dates per initiative; this record builds only dates
  derived from the log, so it changes nothing in the event format.

## Context

The Board shows tasks by state; nothing says how far an initiative is, when it
started or will close, or how fast the team delivers. Observers on a hosted
server (Acme's people on app.acme.example) must read it, and every number must
come from the log (invariants 1 and 3).

## Decision

`agatha_core.progress.compute(doc, events, now_ms=…)` reads the State and the
valid events in canonical order; "now" is a parameter, given by the node from
its clock. It is listed among core's pure modules (`test_purity`). The node
serves it at `GET /api/t/{team}/progress?utc_offset=&stale_days=&velocity_weeks=`
behind the Board's read access: on a hosted server any person signed in to the
project, observers included. The rules:

- **Completion** = the weights of the tasks not cancelled / their count,
  floored to a whole percent (199 done and one in review of 200 is 99, never
  100). A task weighs by how far it got (`WEIGHTS` in `agatha_core.progress`,
  in thousandths of a task): open 0, in progress 12.5 %, in review 25 %, done or
  deployed 100 %; a blocked task keeps 12.5 % if it had started, else 0. The maintainer
  set these weights on 2026-11-05, so starting or opening a pull request moves
  the percentage before the merge. Each task shows its own percent in the
  drill-down. An initiative without a counted task has none.
- **Order**: by completion, highest first; initiatives without a counted task
  after them; cancelled initiatives last; ties by title.
- **Task started** = its first session, or the first observation of one of the
  PRs that count for it, whichever comes first. **Task done** = the latest merge
  of its PRs or evaluation of a close gate in force (the event that made it
  done, as the metrics of record 0057 count it).
- **What moved a task**: the event that put it in its current state: its
  creation (open), first session (in progress), first PR observation (in
  review), the event above (done), the confirmed dependency (blocked), its
  cancellation.
- **Initiative started** = its first task started (none before); **closed** =
  its last task done when the State says done, or its cancellation.
- **Velocity** = tasks done in the last `velocity_weeks` (4) weeks before now,
  per week. **Forecast close** = now + tasks left / velocity, while open and
  with a velocity above zero.
- **Lead time** = created to done; **cycle time** = started to done; medians in
  days, one decimal.
- **WIP** = tasks in progress or in review; **blocked** = the State's blocked
  tasks; **stale** = in progress or in review with no event about the task for
  `stale_days` (14) days. Open tasks are a backlog, not stalled work: tasks
  imported from a tracker would all read stale otherwise.
- **Burn-up**: per day (at `utc_offset`) from the initiative's start (else its
  creation) to its close (else now), tasks in scope (created, not cancelled) and
  done at the end of the day; burn-down is scope minus done. **Throughput**: tasks
  done in each of the last 8 weeks ending today.

## Alternatives considered

- Computing percentages in the web from the Board: a second projection outside
  core (invariant 1), and no clocks.
- Cutting the log at each day and projecting it again (as `metrics` does for one
  window): exact for any rule but quadratic in the log; the milestones above come
  from one pass over the events next to the State.
- Counting open tasks as stale: noisy for imported backlogs.

## Consequences

- Observers on a hosted server read progress like the Board; the page has no
  control that writes.
- The page shows derived dates only. If decision `sha256:72a65a8a…` is signed,
  planned dates come with the spec change in their own PR, and the view adds
  them next to the forecast.
- A task done without a merge or gate evaluation in the log (none today) would
  count as done with no date: it adds to completion but not to velocity.
