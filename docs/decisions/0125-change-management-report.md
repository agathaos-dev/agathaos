# 0125. The change-management report

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha session `sha256:c9e86ec0…` on task "Change-management
  report" (`sha256:4eb4991a…`), phase 6 acceptance criterion 3. The task's brief
  approved event format changes for the missing data within its scope. Spec
  change: SPEC section 6, "Review evidence", "Merge time" and "Merge files",
  with eight structural vectors. Readings: spec question 0045, answered by
  the maintainer with Agatha decision `sha256:4e9e6a6e…`, alternative 1: a merge's files
  are recorded in the log at ingestion.

## Context

A team must answer a security questionnaire from Agatha. For each change merged
in a period it needs to say:

- what changed;
- which agents and people worked on it;
- its evidence and gate results;
- the decisions it was made under;
- who approved it.

The log had most of this. Three facts were missing:

- when the forge merged a PR: a `pr_merged`'s `clock.ms` is when a node
  observed the merge;
- the PR's reviews;
- the files each change touches, which this task records as the files of its
  merge commit.

## Decision

- **Core computes the report.** `agatha_core.report` is pure and deterministic,
  like `agatha_core.metrics`, and the purity test checks it. Its inputs are:
  - the valid events;
  - the window (first and last day, at a UTC offset);
  - the repositories asked for.

  States come from the State `project` computes. Nothing outside the log is
  read: no clone, no forge. The node only renders Markdown and PDF and writes
  the result (`agatha_node.report`, `agatha report changes`).
- **A change** is a PR whose first valid `pr_merged` falls in the window. Its
  time is the `merged_at` the event carries (`merged_at_source: forge`), else
  the event's clock (`observed`). Changes are sorted by that time, then by
  repository and number.
- **The whole log, not a cut.** Evidence and gate results arrive after a merge:
  CI runs on the merge commit, and close gates are evaluated once a task's PRs
  merge (decision 0119). So the report projects the whole log, and the `log`
  section names its last event. States (task, session, decision) are those of
  that log.
- **Decisions in force at the merge.** A decision is listed when it was in
  force at the `pr_merged`'s place in canonical order: signed before it, and
  not replaced by a supersession whose new decision was signed before it. It is
  listed for one of three reasons (`why`):
  - `implements`: a task of the change implements it;
  - `anchor`: an anchor of its proposal matches the change (a file the change
    touched, its repository, PR, commits or tasks);
  - `gate`: a gate evaluated its rule on the change.

  Rules' path globs are not matched in core: the scanner owns glob semantics.
  A rule reaches a change through a gate's evaluation instead.
- **Approvals.** Three kinds:
  - `review`: an approving review on the forge (`result: approved`), with its
    `reviewer`;
  - `task.created`: the person who created the task, accepting a proposal or
    not;
  - `decision.signed`: the persons who signed a decision the task implements.

  Gate configuration and signatures of other decisions are listed with the
  gates and decisions, not as approvals of the change.
- **Evidence of a change** is the union of:
  - the evidence on its commits (State `prs.<key>.evidence`, merge commit
    included);
  - the evidence naming its PR with a `pr` anchor (a review whose commit the
    forge no longer has);
  - the evidence recorded on its tasks that is on no PR (an agent's tests).
- **Files recorded at ingestion** (spec question 0045, alternative 1). When
  ingestion first sees a merge, it reads the files the merge commit changes
  against its first parent (every file of a root commit) from the
  repository's linked clone. The `pr_merged` then carries:
  - `changed_files`: their number;
  - one `file` anchor per file, at the merge commit, sorted by path, at most
    200 (`MAX_FILE_ANCHORS`).

  The bound keeps an event under about 30 KB. A larger merge records its first
  200 paths, and the report shows it `truncated`, with the total. A path that
  is not text in canonical form (not UTF-8, or not NFC) is not named, and
  counts only in `changed_files`.

  A merge commit the clone does not have yet leaves the merge's files
  unrecorded: ingestion never fetches. `agatha ingest` lists those merges
  ("merges without their files"). The dedupe key prevents emitting the merge
  again, so its files stay unrecorded.

  The report reads only those anchors: `files`, `files_state` (`recorded`,
  `truncated` or `not_recorded`) and `changed_files`. A merge without
  `changed_files` shows its files as not recorded, with `files: null`. That
  covers every merge ingested before this change, and no clone is read for
  them. Decisions are matched against the recorded files.

  A change's files are what its merge commit landed, not the union of its
  commits: a stacked PR's commits include those of the PR it was based on. On
  agathaOS, #31's commits touch 91 files, among them all 33 that #32 landed,
  while #31's merge commit landed 59.
- **Ingestion.**
  - The `pr_merged` emitted from GitHub carries `merged_at` as the API returns
    it, when it has the SPEC form.
  - When ingestion first sees a merge, it lists the PR's reviews
    (`GET /repos/{owner}/{repo}/pulls/{number}/reviews`, paginated). Each
    submitted review becomes `evidence.recorded(review)`, emitted before the
    `pr_merged`:
    - `result`: the state in lower case;
    - `reviewer`: the login, absent for a deleted account;
    - `ref`: `<number>/<review id>`;
    - refs: the `pr` anchor and the reviewed commit.

    A review without `submitted_at` is skipped.
  - Merges already in the log keep no `merged_at` and no files, and their
    reviews are not listed.
- **Summary.**
  - `facts` counts the changes by task, agent session, approval, CI, tests,
    analysis, gates and decisions.
  - `answers` gives one deterministic English paragraph for each common
    questionnaire item: `review`, `ai_control`, `approval`, `evidence`.
- **Formats.**
  - JSON: indent 2, sorted keys, a final newline. Its schema is
    `docs/specs/report.schema.json`, version 1.
  - Markdown: a summary, then one table per change.
  - PDF: decision 0126.

  The JSON of the ten-change fixture log is pinned byte for byte by
  `core/tests/fixtures/report_changes.json`.

## Alternatives considered

- **Cut the log at the end of the window**, as `agatha metrics` does. Rejected:
  a change merged late on the last day would show no CI on its merge commit and
  no close-gate result.
- **Files read from local clones at report time** (the first implementation in
  this task). Its upsides:
  - it covered the merges already in the log;
  - git objects never change.

  Not chosen: the report would depend on what clones a node has, not on the log
  alone (spec question 0045, alternative 0).
- **Files from GitHub's PR files endpoint** (alternative 2). Not chosen: it is
  per PR, not per merge commit, and capped at 3,000 files.
- **Match rule globs in core.** Rejected: a second glob implementation could
  diverge from the scanner's. Gates already record which rules they evaluated.
- **List reviews on every pull listing.** Rejected: one more request per PR
  per cycle. Reviews that matter for approval exist when the PR merges.

## Consequences

- A questionnaire is answered from one command, and the JSON is a stable
  contract: schema version 1, pinned byte for byte by a fixture.
- One more request per merged PR, when the merge is first seen: the reviews
  listing (more pages for more than 100 reviews). Every recorded cassette that
  merges a PR answers it.
- The same log gives the same report on any node, with or without clones.
- A merge ingested before its merge commit is in the node's clone keeps no
  files. On agathaOS, a node whose clone is fetched only after GitHub reports
  merges records few files. Fetching in ingestion is a follow-up, not done
  here.
- The report of a past period can change as the log grows: evidence or gate
  results recorded later count, and the `log` section names the last event read.
- Merges ingested before this change have no `merged_at`, no files and no
  reviews. Spec question 0045 keeps that reading (items 2 and 5, and item 1 for
  files).

