# 0107. Task briefs, task updates and task → decision links

- Status: Accepted
- Date: 2026-10-26
- Source: the maintainer's phase 6 plan (task briefs in Agatha, imported from the
  tracker when there is one; Shortcut stories enter as system task proposals that
  a person accepts), which approved this change of the event format (docs/ARCHITECTURE.md,
  invariant 6); Agatha session on task "Task briefs and decision links: spec
  and core"
  (`sha256:2f775e21c9dec527d42fff802ad5912a31be656191022165c20ab599f7364a84`)

## Context

Agatha holds the past and the present of the work, but not its future: a task's
scope and acceptance criteria, the decisions it must apply and the reasons
behind them live in repo files (`docs/PHASES.md`, `docs/spec-questions/`,
`docs/handoff.md`) and in chat. A session that starts on a task with no prior
context cannot find them in Agatha. The maintainer approved the line: `SPEC.md`, the
catalog, the vectors and the component specs stay in the repo; questions,
decisions with their rationale, task scope and the plan live in Agatha.

## Decision

- **Briefs are separable content.** Three plaintext kinds, each with only `text`
  (Markdown, at most 32 KiB like every plaintext): `task.brief` on
  `task.proposed`, `task.created` and `task.updated`; `initiative.brief` on
  `initiative.updated`; `decision.rationale` on `decision.proposed`. They are
  encrypted with the key of their scope and suppressible like session summaries
  (SPEC section 3). The projection never decrypts, so readers ignore a kind that
  does not match its event.
- **`task.updated`** (`task`, `changes`; actors `person` and `system`; roles
  `dev`, `decider`). `changes` is a closed object with optional `title` and
  `implements`; a field outside it is `data_invalid` on receipt. `changes: {}`
  carries a brief alone. The latest update in canonical order holds;
  concurrent updates are not conflicts.
- **`implements`**, a sorted list of decision ids without repeats, optional on
  `task.proposed` and `task.created`; in `changes` it replaces the whole list,
  and `[]` clears it. Each entry is a `decision.proposed` in the event's causal
  history (`reference_unknown`), not restricted by scope.
- **Connectors propose.** `task.proposed` allows `system` actors, which must
  carry a `tracker` anchor (`not_tracked`). A system's `task.updated` needs a
  `tracker` anchor naming the same item (`system`, `type`, `id`) as one of the
  proposal the task accepted (`not_tracked`), and never changes `implements`
  (`role_missing`). A person's needs `dev` or `decider` covering the task's
  initiative.
- **State** (SPEC appendix A, "Tasks"): a task's `title`, `implements` (the
  latest update that sets it, else `task.created`, else the accepted proposal,
  else `[]`), `brief` (`{event, hash, key_scope, suppressed}` of the latest
  content-carrying event among its updates, its creation and the accepted
  proposal) and `tracker`; a proposal's `implements`, `content` and `tracker`;
  an initiative's `brief`; a decision's `implemented_by` and `implementation`
  (`pending`, `in_progress`, `done`, over its tasks not cancelled).
  `PROJECTION_VERSION` is 11. A task's `content` gives way to `brief`: no task
  in agathaOS's log carried content, and no reader used it.

## Alternatives considered

- **`changes` as a free object checked in the projection**, like
  `initiative.updated` (`invalid_changes`). A closed object is checked on
  receipt, the same on every node, and keeps the door shut to fields a connector
  should not touch (state, initiative). Kept `initiative.updated` as it is.
- **Separate fields instead of `changes`** (`title` and `implements` at the top
  of `data`). `changes` keeps the shape of `initiative.updated` and tells an
  absent field from one cleared to `[]`.
- **`implements` restricted to the task's scope** (the team's and its
  initiative's decisions). A task often applies a team decision or one taken in
  another initiative; restricting it would push people to duplicate decisions.
  Who may read a decision is a content question, already handled by key scopes.
- **Import epic descriptions as initiative briefs.** `initiative.updated` is
  person-only (it needs `decider`); letting a connector update an initiative
  would let a tracker change priorities and repos. Epics' descriptions are not
  imported; a person writes the initiative's brief.
- **Refresh a proposal's brief before acceptance** (a system `task.proposed`
  superseding the earlier one, or updates of proposals). It adds a lifecycle to
  proposals for a short window; a story edited while its proposal waits gives
  its `task.updated` once a person accepts the proposal (spec question 0037).
- **Equality of whole tracker anchors.** Anchors may carry other fields (a URL, a
  title) that change; the item is its `system`, `type` and `id`.
- **A conflict for concurrent task updates.** Titles and briefs are not
  authority: the latest in canonical order is enough, and a conflict would fill
  the inbox with edits.

## Consequences

- **Release order.** A node whose core predates this change stores a
  `task.updated`, or a `task.proposed` by a system, as invalid (`unknown_type`,
  `actor_kind_not_allowed`), and invalid events are never rewritten (SPEC
  section 8). Every node of a team, and the base checkout of the `agatha-gate`
  GitHub Action, runs this core before a connector or a person emits them.
- agathaOS's own log (778 events) projects with this core to the same rules,
  gates, gate results and task states, 0 invalid; only the new fields differ.
- The node, the MCP tools, `agatha_task_context` and the SessionStart hook (task 4)
  and the web views (task 5b) build on these fields; nothing emits briefs or
  `task.updated` until then.
- Readings left open: spec questions 0036 (task updates and trackers) and 0037
  (briefs and a decision's implementation).
