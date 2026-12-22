# 0109. The Board and the History in the web, read-only

- Status: Accepted
- Date: 2026-10-25
- Source: Agatha session `sha256:a83a227a…` on task "Board and History views
  in the web (read-only)"
  (`sha256:7be470683ae3980dcbadc00abf5fd7db733385099ce3c6b8e8322b2a2558ab3d`),
  phase 6 plan; for review in its PR. It extends decisions 0058 and 0060 (core
  reads, node views, the web computes nothing) and changes no event format,
  State document or projection, so no Agatha decision was proposed.

## Context

Spec 06 lists two views not built yet: the Board, "tasks by computed state per
initiative. No drag to change state", and the History, "events for a file or
symbol". Phase 6 acceptance says "Board shows no control that moves a task to
done by hand". `GET /state` gives task ids by state and initiatives with their
task ids, but no titles, pull requests or blockers. `GET /history?anchor=`
gives the matching events, but not which task or decision each belongs to,
which only the State knows (a session's task, a decision's history).

Queue proposals and their reordering by drag come later (task 6); task briefs and
decision rationale in the views after task 3 and task 4 (task 5b).

## Decision

- **`GET /api/t/{team}/board`** (`agatha_node.board`). Initiatives in the order
  of their creation in the log (canonical position of the `initiative.created`),
  each with `id`, `title`, `state`, `priority`, `repos` and its `tasks` in the
  order core lists them: `id`, `title`, `state`, `prs` (`repo`, `number`,
  `state` of the PRs that count) and `blocked_by` (empty unless blocked). All
  read from core's State. Only GET is routed: the Board never writes.
- **`GET /api/t/{team}/history?anchor=<JSON>`** (`agatha_node.history`). As
  before, the valid events in canonical order with an anchor or ref holding
  every field of the wanted anchor, with `id`, `type`, `actor`, `clock`,
  `data`. Each event adds:
  - `anchors`: those that matched;
  - `tasks`: the tasks whose timeline lists it, by core's `task_events`;
  - `decisions`: the decisions it is, or whose `history` lists it;
  - `invalid`: core's reason, when it is invalid by authority.

  The answer adds `tasks` (`title`, `state`) and `decisions` (`subject`,
  `state`) of those named.
- **Board page (`/board`).** Each team of the node, an initiative filter
  (`?initiative=<id>`, kept in the address), the initiatives with their states,
  and one column per task state core computes, in the order work goes through
  them: `open`, `in_progress`, `blocked`, `in_review`, `done`, `deployed`,
  `cancelled` (a state core adds later gets a column after these). A card shows
  the title (linked to the Task view), the state, the PRs and the tasks it
  waits for (linked), and the initiative when all are shown.
- **No control moves a task.** The page receives `BoardApi = Pick<Api, "info" |
  "board">`, so its code cannot make a draft; `pnpm typecheck` pins that type.
  Cards have no button and nothing is draggable. A vitest drags a card onto
  Done, clicks it and presses keys on it, and finds it in its column with only
  the two GETs made; the e2e does the same drag in Chromium against a real node
  and finds the log unchanged.
- **History page (`/history?team=&kind=file&repo=&path=`, or
  `kind=symbol&symbol=`).** It asks the node for the anchor without `commit` or
  `line`, so a file's History spans every commit and line. Each event shows its
  type, actor, time, what it says (subject, title, attempt result, delivery,
  evidence), the anchors that matched (a GitHub file anchor linked to its line,
  as decision 0088) and links to its tasks and decisions. A form looks up any
  repository and path or symbol, and the team when the node is in several.
- **Links.** The Task and Decision views link their `file` and `symbol`
  anchors to the History; other anchors stay text. The navigation adds Board
  and History; the node serves both pages (`WEB_PAGES`).

## Alternatives considered

- **Extend `GET /state` instead of a new endpoint.** It is the CLI's and
  others' summary; adding titles, PRs and blockers to every task there grows a
  response that other readers do not need.
- **Order initiatives by `priority`.** It is an integer or a label
  (`int | str`), so there is no order between `2` and `high`. Creation order is
  total; the priority is shown.
- **Compute "which task an event belongs to" in the browser** from `data.task`
  and `data.session`. It would need the session → task map, and repeat core's
  `task_events` (deliveries of a task's PRs, commit evidence, gate targets). The
  node runs `task_events` over the few matching events instead.
- **History of a file at one commit.** The Task view's anchors carry a commit;
  linking with it would show only that commit's events, mostly the one already
  on the page.
- **A drag that proposes nothing yet (disabled drop targets).** Task 6 adds drag
  for queue proposals; until then the Board has no drag handlers at all.

## Consequences

- `GET /api/t/{team}/history` answers more fields; existing fields are
  unchanged.
- Task 6 can add a queue proposal panel next to the columns; whatever moves there
  is a proposal a person confirms, never a task state.
- Readings left open are in `docs/spec-questions/0035-board-and-history-readings.md`.
