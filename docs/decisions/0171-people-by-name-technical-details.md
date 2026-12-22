# 0171. People and agents by name; ids behind "Technical details"

- Status: Accepted
- Date: 2026-11-01
- Source: Agatha task "People and agents by name; ids and technical
  fields behind \"Technical details\"" (`sha256:d747d2ca…`), session
  `sha256:01dce30b…`. The maintainer chose the direction on 2026-11-01 (the task's brief).

## Context

The Task, Decision, Inbox and History views showed who did what as raw
actors (`p_example · claude-code`), and short ids, merge and commit shas, gate
ids, evaluator key ids, rule codes and "Invalid by authority (role_missing)"
next to what a person reads. Those are for whoever debugs the log, not for
deciding.

## Decision

- One reusable fold, `TechnicalDetails` (ui.tsx): a `<details>` closed by
  default, the same for every role, listing label and full value (ids, hashes,
  keys, actor as recorded, rule code, reason code). With nothing to list it is
  not shown.
- Names come from the node, not the browser: the pages read the team's
  members view (`GET /api/t/{team}/members`, the same read access as the
  views) and name a person by the name the log gave them (`names.ts`). An
  agent reads "claude-code for Ana", a system working for a person "git for
  Ana", a system on a node "agatha-scan on n_ci", a key "the key of n_ci
  (Ana)". With no name the page says "someone", "an unnamed key", "a task",
  never the id. A team's founder has no name in the log (core names them by
  their id), so they read "someone" until the log can name them: raised to
  the deciders as a signal (`sha256:3feccdba…`), with the extra members
  request.
- Task view: the timeline reads "Task created by Ana."; the summary strip
  drops its id; gate names drop their short id ("close gate"); evidence,
  gate results and evaluations drop theirs; merge and commit shas, gate ids,
  evaluator keys and the rule code of the decisions it implements move into
  the fold; "Invalid by authority (role_missing)" becomes "Not valid: signed
  by someone without that role. It changed nothing." (`invalidText`).
- Decision view: the rule code, rule version, step ids and the decision id
  move into the fold; a rule reads "Signing it puts a rule in force, which
  gates check on every change."; the "History" heading becomes "What
  happened"; steps a supersession links read by their titles.
- Inbox details: severity reads as urgency ("High urgency"), "Anchors" as
  "Where in the code", "Evidence" as "Checks and results"; the item's subject,
  severity, evidence, task and event ids go into the fold; tasks and targets
  by title; the person of a queue or role conflict by name, the sign preview
  included. The initiative filter lists titles.
- History: each event reads as a sentence by name; its ids, the tasks and
  decisions it belongs to and its reason code go into the fold.
- Anchors keep their commit (`src/pay.py:12 @c0ffee12`): it says where the
  anchor points and links there.
- Settings keeps `scopeText`, `keyText` and `decision.gate` as they were (phase 15 task 21
  works there); these views use `scopeName`, `keyName` and `names.gate`.

## Alternatives considered

- Compute a name from the id in the browser (`p_example` → "Ana"): rejected by
  the brief; names come from data the API returns.
- One fold per page: the ids lose the row they belong to. A fold per entry,
  closed and small, keeps them next to what they identify.
- Keep the waiting draft's short id ("Draft ffffffff waits for your
  signature."): kept, it is what the Sign page and the CLI match (phase 15 task 23
  replaces it with a fingerprint phrase).

## Consequences

- Every page that names people reads the members view once more. The views
  could carry their names instead; raised with the founder's missing name.
- Until the log names a team's founder, the founder reads "someone" on these
  pages (the e2e tests, whose teams a founder created, say so).
- Tests check, for fixtures with persons, agents and gates, that no short id,
  `p_` id, `sha256`, key id or rule code shows outside the fold, and that the
  fold holds them (`web/src/testing/technical.ts`).
