# 0060. Task view: core reads why, the timeline and the actions; summaries only behind a token

- Status: Accepted
- Date: 2026-10-23
- Source: Agatha session `sha256:3cef0fa8…` on task "Web: Task view"
  (`sha256:016500b511015e5d7d7a8b8a51e1702aef3eae7c0ff12e71ce7648f4bdcff010`),
  from the brief of the coordinating session; for review in its PR. It
  follows the pattern of decision 0058 and changes no event format, State
  document or projection, so no Agatha decision was proposed.

## Context

`docs/specs/06-web-queues-connectors-report.md` lists a Task view: a timeline
of sessions, attempts, deliveries per repo, evidence, decisions, gate results
and anchors. The brief adds the computed state and why it holds, PRs per repo
with their state, CI evidence under PR tasks, decisions in the task's scope,
session summaries only when the node returns them decrypted, and actions as
person drafts signed on the Sign page (for example cancelling a task when the
catalog allows it). The board rule applies: no control moves a task's state by
hand. The browser computes no state, and any derivation belongs in core
(docs/ARCHITECTURE.md, invariant 1).

`GET /api/t/{team}/tasks/{id}` returned core's task document, its sessions,
its evidence and the gate results on the task only. Which events are about a
task, why its state holds, and the gate results on its PRs were not served.
The MCP tools had their own answers: `agatha_history(task=)` selected events by
`task`, `session` and `sessions` only, and `agatha_task_context` filtered the
decisions in scope in the node.

The read routes answer loopback without a token, and spec question 0006 notes
that a DNS-rebinding page can read them. A session summary is free text that
decision 0047 keeps encrypted.

## Decision

- **Core reads the task** (new pure module `agatha_core.task_view`, read-only
  like `metrics`): `task_basis` (the conditions of the task's state that hold:
  `no_session`, `no_pr`, `pr_open`/`pr_merged` per PR, `close_gate` with its
  result or `no_close_gate`, `deployed`, `blocked_by` with each blocker's state,
  `cancelled` with the event); `task_events` (ids of the events about the task
  in the order given, which the node gives canonical: its creation and the
  proposal it accepted, events naming the task, its sessions or its
  dependencies, its evidence including commit evidence of its PRs, the
  deliveries of its PRs and the deployments of their merge commits, and gate
  evaluations of the task or its PRs; events invalid by authority stay and are
  flagged); `task_decisions` (the team's and the initiative's decisions, not
  rejected, in proposal order); `task_gate_results` (on the task and on its PRs
  that count); `task_actions` (`task.cancelled` when the person holds a role
  the catalog lists for it in the team or the initiative, and the task is not
  done, deployed or cancelled). `projection.target_key` is now public.
- **The node serves the view** (`agatha_node.tasks`): core's document and core's
  reads, plus lookups that derive nothing: each timeline event's type, actor,
  time and data (`invalid` with the authority reason), the evidence with its
  actor, time and `refs`, the gates and tasks named, the timeline's distinct
  anchors, the initiative's title, and the person's unsigned drafts acting on
  the task. `gate_results` now maps gate to target to result, PR targets
  included.
- **Summaries only behind a token.** Session summaries are decrypted by the
  node for its person, and only when the request carries the API token or a
  web session (the page always sends its session token). Loopback reads
  without a token get the session documents without `summary`. The browser
  never decrypts.
- **Cancelling from the web.** `POST /api/t/{team}/drafts` takes
  `task.cancelled` (`task`) when `task_actions` allows it; one unsigned draft
  acts on a task at a time. The draft context names the task and its state for
  the Sign page, whose `back` link now accepts a decision or a task path.
- **Pages and links.** The view is at `/t/{team}/tasks/{id}`. Inbox items link
  the tasks they name (queue proposals, both ends of a dependency proposal, a
  rule violation on a task); the Decision view lists the tasks of its
  initiative (`tasks`, empty for a team decision, which covers every task) and
  links gate results on tasks.
- **One reading for agents and people.** `agatha_history(task=)` returns the
  events of `task_events` (plus anchor matches), and `agatha_task_context` the
  decisions of `task_decisions`.

## Alternatives considered

- State reasons and timeline membership in the State document (`tasks.<id>.basis`):
  the projector has every input, deployments included, but it changes the
  document shape (a `projection_version` bump while another session works on
  the inbox) for data only one view needs.
- Selecting timeline events in the node, as `agatha_history` did: linking PRs,
  deployments and commit evidence repeats projection knowledge outside core.
- Summaries on every read, as `agatha_task_context` returns them over MCP:
  the MCP server is a child of the agent's process, while the HTTP read routes
  answer any local process or rebinding page without a token.
- Offering cancellation in every state the authority rule allows (all but
  cancelled): a cancellation of a done task hides its done state for good;
  left to spec question 0012.
- A board-like state control on the page: refused by spec 06; the state follows
  sessions, PRs and gates.

## Consequences

- Agents and the web see the same timeline and decisions for a task; the MCP
  history of a task now also lists PR deliveries, deployments, commit evidence,
  gate evaluations and dependencies.
- A web session can draft `task.cancelled`, still signed with the passkey on
  the Sign page, which shows the task's title.
- Readings left open: `docs/spec-questions/0012-task-view-readings.md`.
