# 0167. The Task view laid out for reading

- Status: Accepted
- Date: 2026-11-01
- Source: Agatha task "P15.19 Task page opened from the Board: tidy spacing and
  order, simple changes only" (`sha256:a36b7b02…`), session `sha256:3c7651f8…`.

## Context

The Task view reused the Decision page's classes and stacked eight bordered
boxes. Plan and the references had no heading of their own, decisions showed
up in three places, empty groups each kept a heading and a "none" line, and
nothing led back to the Board a person opened the task from.

## Decision

- A Board card and the queue's links open the task with `?from=<Work view>`,
  the Board's filters included (`taskFrom`, routes.ts). The Task view reads it
  back with `workFrom`, which accepts only `/board` and keeps only the Work
  view's own parameters (`view`, `initiative`, `owner`, `q`, `group`), so a
  crafted `from` cannot point elsewhere. It shows "← Board" (or "← Next and
  queue") and the sidebar marks that Work view as current.
- Under the title, a summary strip: state, initiative, latest pull request,
  blocked by, last session by, id. "Last session by" is the person of the
  latest session: the Board's owner also reads confirmed queues, which the
  task API does not return, and this task changes no API.
- Sections, in this order, inside one panel split by dividers: Why this
  state (with its action), Brief, Plan, Pull requests, Timeline, References.
  Plan and References get h2 headings.
- Plan lists the decisions it implements, then the other decisions in its
  scope, so each decision is listed once (the edit form's checkboxes stay).
  A group with nothing in it is left out; an all-empty Plan or References
  says so in one line.
- Spacing: space-5 between sections, space-2 inside, space-4 above a
  sub-heading; the page keeps `--page-max` (68rem).
- One column at every width. A two-column layout would break the reading
  order on a phone or leave gaps beside long gate evaluations.
- Display only: no API, spec or projection change. Strings live in
  `web/src/i18nTask.ts` (`en`, `es`, `pt-BR`).

## Alternatives considered

- Owner computed like the Board's: it needs the queues, which means an API
  change, and this task is display only.
- Keep "Decisions in its scope" in References: it repeats the decisions
  that Plan already lists.
- Two columns on wide screens: left out to keep it simple (see above).

## Consequences

- A link to a task from anywhere else (inbox, decision, initiative) has no
  `from` and shows no back link; the browser's back button still works.
- The Sign page links back to the task without `from`, so after signing the
  back link to the Board is gone until the task is opened from it again.
- The a11y "task" view opens from the Board, and its screenshots now include
  768 and 375 px.
