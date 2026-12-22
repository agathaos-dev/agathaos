# 0191. ClickUp: a task worked in Agatha is no longer followed, and ClickUp shows it

- Status: Accepted
- Date: 2026-11-04
- Source: Agatha task "ClickUp: a task worked in Agatha is never brought back or
  overwritten, and ClickUp shows it as being worked on" (`sha256:55a8ac2d…`),
  sessions `sha256:d9ca424b…` and `sha256:7ec5dd91…`. The maintainer asked on 2026-11-04,
  after rewriting the scope of 13 imported tasks in Agatha, that tasks worked in
  Agatha are not brought in again and that ClickUp moves them to a "working"
  status. The maintainer signed Agatha decisions `sha256:a1d394b6…` (what "worked" is) and
  `sha256:325da99f…` (a status chosen per list), both with alternative 0.
  Amends record 0188, whose "Agatha never writes to ClickUp" no longer holds. No
  change to the event format.

## Context

Record 0188 follows every accepted ClickUp task: a later edit of its name or
description in ClickUp gives a system `task.updated` that replaces the title or
brief a person wrote in Agatha. Re-importing a task a proposal names is already
refused (409), and the picker marks it imported. Nothing in ClickUp shows that a
task is being worked on in Agatha.

The ClickUp API v2 (checked on 2026-11-04 at developer.clickup.com/reference,
Update Task) gives `PUT /v2/task/{task_id}` with fields in the body, among them
`status`, a string (its example: `"in progress"`). It answers the updated task,
whose `status` is an object (`status`, `type`, ...). The page lists no error
answers and does not say whether the name must be one of the list's statuses or
in which case.

## Decision

- **Worked.** An Agatha task is worked when any of these holds, read from core's
  projection and the log's valid events only (`agatha_node.clickup.worked_tasks`):
  a valid `task.updated` by a person on it; a session started on it; a PR counted
  on it (a PR closed without merge is not, as in the projection); a computed state
  other than `open` and `blocked`. A confirmed dependency is not work on the task.
- **Once worked, never followed again.** The poll leaves the task out: no
  `task.updated` from ClickUp, and a list that holds only worked tasks costs no
  listing. It stays out even if the work stops: the log keeps the session or the
  person's edit.
- **The picker says so.** Each task row carries `worked`; the page shows
  "Imported, worked in Agatha" and the row cannot be checked. Importing it again
  is refused (409), as for any accepted task.
- **A status chosen per list.** In the picker, for each list, a dev chooses one
  of the list's statuses, or none (the default). `PUT
  /api/t/{team}/clickup/lists/{id}/working {status}` checks the name against the
  list's statuses (`GET /v2/list/{id}`) and keeps it in `teams/<team>/clickup.json`
  with the connector's other bookkeeping. ClickUp statuses are per list, so one
  choice per team would not fit every list.
- **Written once.** At the end of each poll, every worked task whose list has a
  status chosen and whose status was not written yet gets `PUT /v2/task/{id}
  {"status": <the name as the list gave it>}`. When ClickUp answers with that
  status (compared without case), the task is recorded in `written` and never
  written again: a person who moves it elsewhere in ClickUp keeps their choice,
  and choosing a status later writes only tasks not written yet. A 429 ends the
  poll; any other refusal, or an answer with another status, is noted and tried
  again at the next poll. This is the only write to ClickUp.
- **Losing the bookkeeping** loses the chosen statuses and the lists of the
  tasks: a worked task whose list is not known is not written, so a status is
  never written twice, at the cost of the writes not made yet.
- **The token must be allowed to edit tasks.** A personal token acts as its user;
  that user needs to be able to change the tasks' status. The quickstart says so.
- **Tests.** The test kit answers `PUT /v2/task/{id}`: with the task, its status
  changed, for a status of its list; with 400 for another, a guess the page does
  not document, until a recording settles it.

## Alternatives considered

- **Keep following, but never replace a brief a person wrote.** It would still
  rename a task whose scope a person rewrote, and mix two sources on one task.
- **Only a person's `task.updated` stops the following.** A task an agent is
  working on would still change under it when ClickUp is edited.
- **A tag or a comment instead of a status** (alternatives 1 and 2 of
  `sha256:325da99f…`). They leave the team's workflow untouched but do not move
  the task on ClickUp's board, which is what was asked.
- **Follow Agatha's computed state, as Shortcut's labels do** (record 0123).
  Moving a ClickUp task on every state change would take the team's statuses
  away from it; one move, once, says "being worked on" and leaves the rest to
  the team.

## Consequences

ClickUp stays the source of a task only until someone works on it in Agatha; from
then on, a list with a status chosen shows it in ClickUp. A poll spends one more
request per newly worked task.

Left for later: a recording of `PUT /v2/task/{id}` against a real list, to settle
the error answer for an unknown status and whether the name's case matters.
