# 0134. A repository's history from a date

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha task "R1 Import an existing repository's PR and CI history
  (--since)" (`sha256:0a375762…`), session `sha256:0958be0d…`.

## Context

- **A pilot's baseline starts with history.** Agatha must learn a
  repository's past PRs and CI before any task exists.
- **Most of it was already there.** Since decision 0125, a merge carries
  `merged_at`, its reviews and `file` anchors. `ingest git --since` and
  `ingest ci --since` existed.
- **But `ingest git --since` bounded only the local commit walk.** The GitHub
  PR listing still stopped at the cursor, and it was a conditional request: once
  a node had ingested, an earlier `--since` could not reach older PRs.
- **`--since` was passed through as given.** git reads many forms ("2 weeks
  ago"), but GitHub's `created` filter takes ISO 8601 only.
- **PRs without a task had no name.** The State kept them in `prs` with
  `tasks: []`. The report counted only `with_task` and printed "none: not
  tracked in Agatha".

## Decision

- **`--since D`** takes `YYYY-MM-DD` (start of the day, UTC) or
  `YYYY-MM-DDTHH:MM:SSZ`, else exit 2. It is passed normalized to git and to
  GitHub (`created=>=D`, checked against GitHub for both forms; fixtures
  README).
- **`ingest git --since D`** lists the PRs updated since `D`, skipping those
  merged before it. The listing is unconditional. The PR cursor keeps the
  newest `updated_at` seen and never moves back.
- **Changes without a task** are merged PRs whose `prs.<key>.tasks` is
  empty. The node's state summary (`GET /api/t/{team}/state`,
  `agatha_status`) lists them as `changes_without_task`. Doing so reads the
  projection and computes no state. The report adds the fact `without_task`
  (report schema), a "Changes without a task" row, and that label on each
  such change.

## Alternatives considered

- **Filter PRs by `created_at`.** A PR opened before the date and merged after
  it is part of the period's changes, so filtering by creation would miss it.
- **Keep merges before `D` that were updated after it.** A comment on an old
  PR would then pull its merge into the baseline. The brief asks for the PRs
  merged from that date.
- **A State field in core for changes without a task.** That changes the
  State's shape (spec appendix A) and needs a spec decision. `prs.<key>.tasks`
  already says it.

## Consequences

- **A pilot's history is one command per source.** `agatha ingest git --since D`
  and `agatha ingest ci --since D`. On agathaOS since its first commit
  (2026-10-21), in a throwaway team, they imported 59 merged PRs and 393 CI runs.
  The regular ingestion afterwards found nothing new.
- **`--since` no longer takes git's relative dates** ("2 weeks ago"). It
  exits 2 and names the two forms it takes.
- **Reviews of merges already in the log** are still not listed again (spec
  question 0045, item 5 a). `--since` imports a merge's reviews only when it
  first sees the merge.
- **The web does not show changes without a task yet.** They show in the
  state summary, the MCP status and the report.
