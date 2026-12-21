# 0056. Decision index lists only 0001-0025; later decisions are record files

- Status: Accepted
- Date: 2026-10-23
- Source: Agatha session on task "Decision index without merge conflicts"; for review in its PR

## Context

`docs/DECISIONS.md` was a table with one row per decision, and every record under
`docs/decisions/` had to be matched by a row (`tests/test_decisions.py` checked
both ways). Decisions 0026 to 0055 were added by pull requests that ran in
parallel, and each appended its row at the end of the same table. Git sees two
insertions at the same place, so every rebase after the first merge conflicted in
that file, whoever won the race. The conflict is mechanical and never about
content, but it cost a rebase or a merge of `origin/main` on almost every PR.

The numbers had a similar problem, solved by sessions agreeing on ranges
(0052-0053 for one task, 0054-0055 for another). That works for numbers because
each session creates its own file; a shared table cannot work that way.

## Decision

`docs/DECISIONS.md` keeps the table for 0001-0025, the decisions taken before and
during phase 0, and says that later decisions (0026 onward) are recorded only as
`docs/decisions/NNNN-title.md`. The rows for 0026-0055 are removed; their records
stay as files and the git history of `docs/DECISIONS.md` keeps the one-line
reasons. The file explains how to list the records (`ls docs/decisions/` and the
first line of each file).

Writing a decision is now one new file and nothing else. `CLAUDE.md`,
`docs/MEGAPROMPT.md`, `CONTRIBUTING.md`, `README.md` and the template say so.

`tests/test_decisions.py` enforces it: the table lists exactly 0001-0025 once
each, each row has exactly one record, no row has a number above 0025, and every
record file other than the template has a unique four-digit number, the title
line, a valid status and the four sections in order. A record in the folder no
longer needs a row.

## Alternatives considered

- Keep the table and tolerate the conflicts: it is what failed; every parallel PR
  paid for it.
- Generate the table from the records and commit it: two PRs would still change
  the generated file at the same place, and a CI check that it is up to date
  would fail on every rebase.
- Generate it on demand (a script or a command) and do not commit it: the same
  information as the folder listing, plus a script to maintain. The `ls` and
  `head` commands are enough until the web decision view exists (phase 4).
- Split the index into one file per decision: it is the record file itself.
- Remove the table altogether: rows 0001-0025 are the short list of foundational
  choices that the README and the phase plan point to, they are frozen (changing
  one needs a superseding decision), so they never conflict.

## Consequences

- Parallel PRs that add decisions no longer touch a common file; rebases stop
  conflicting there.
- Two PRs that pick the same number still collide on the number, not on a table:
  the unique-number test fails after the later rebase, which is the signal to
  renumber. Sessions keep reserving ranges.
- The one-line reason of later decisions is no longer in a table; the record's
  Context and Decision sections carry it. Finding a decision means listing the
  folder until Agatha itself hosts the decisions (phase 4).
- A new numbered row in `docs/DECISIONS.md` fails the tests.
