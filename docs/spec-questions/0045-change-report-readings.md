# 0045. The change-management report: readings left open

- Status: Resolved
- Found in: phase 6, `agatha report changes` (decisions 0125 and 0126)
- Proposed to the maintainer in Agatha (2026-10-27): decision
  `sha256:4e9e6a6e3e41b9188b4a30e6de9b91e67613b7dfcf498b38879b7139aa8bc10c`,
  alternative 0 recommended (the readings implemented), one alternative per
  other option below.
- Pinned by:
  - `core/tests/test_report.py`;
  - `node/tests/test_report_changes.py`;
  - `node/tests/test_ingest.py::test_documented_examples_are_accepted`.

SPEC section 6 now types `merged_at` on a merge and `reviewer` on review
evidence. It does not say what a change-management report reads, and some
choices of decision 0125 could go another way.

## Ambiguities and the reading implemented

1. **Where a commit's files come from.**
   - Implemented: read at report time from the team's linked clones on the
     node (`git diff-tree` against the first parent). A commit no clone has
     gets `files: null`.
   - Options:
     - (a) as implemented;
     - (b) `file` anchors on `pr_merged`, read from the clone at ingestion: the
       log alone gives the report, but a merge ingested before its merge
       commit is fetched stays without files;
     - (c) from GitHub, `GET /repos/{owner}/{repo}/pulls/{number}/files`, as
       `file` anchors on `pr_merged`: per PR, not per commit, and limited to
       3,000 files.
2. **Merges without `merged_at`** (every merge ingested before this change).
   - Implemented: their time is the `pr_merged`'s clock, marked
     `merged_at_source: observed`. On agathaOS a node observes a merge within
     one serve cycle (five minutes).
   - Options:
     - (a) as implemented;
     - (b) leave them out of the report.
3. **Approvals of a change.**
   - Implemented, three kinds:
     - an approving forge review;
     - the person who created each task;
     - the persons who signed the decisions a task implements.
   - Options:
     - (a) as implemented;
     - (b) also the signers of decisions listed by anchor or gate;
     - (c) not the task's creation: only reviews and signatures.
4. **When a decision counts as in force.**
   - Implemented: at the `pr_merged`'s place in canonical order. A decision
     signed between the forge's merge and its observation counts.
   - Options:
     - (a) as implemented;
     - (b) by clock: its signature's `clock.ms` before the merge time.
5. **Reviews of merges already in the log.** Ingestion lists reviews when it
   first sees a merge, so earlier merges have none. agathaOS's PRs have no
   reviews: GitHub answered `[]` for #31, #36, #45 and #51 on 2026-10-27.
   - Options:
     - (a) as implemented;
     - (b) `agatha ingest reviews --since DATE`, listing the reviews of PRs
       merged since a date.
6. **The window.** Days start at `--utc-offset`, by default this machine's
   offset, as in `agatha metrics`. The JSON records the offset.

## Proposed SPEC wording

None: the readings are about the report and ingestion, not the event format.

## Proposed vectors

None.

## Resolution

The maintainer answered on 2026-10-27 with Agatha decision
`sha256:4e9e6a6e3e41b9188b4a30e6de9b91e67613b7dfcf498b38879b7139aa8bc10c`,
alternative 1: item 1 (b). The other items keep the readings implemented
(2 a, 3 a, 4 a, 5 a). Applied in phase 6, PR #52 (decision 0125):

- **SPEC section 6, "Merge files".** A `pr_merged` MAY carry `changed_files`.
  With it, its `file` anchors at the merge commit name those files, sorted by
  path, possibly fewer. Typed by core and the reference, with three
  structural vectors.
- **Ingestion.** On the first sight of a merge, the node reads the merge
  commit's files from the linked clone, against its first parent. It writes
  `changed_files` and at most 200 `file` anchors. Paths that are not text in
  canonical form are left out. A merge commit the clone does not have leaves
  the merge's files unrecorded, and `agatha ingest` lists those merges.
- **The report** reads only the log: `files`, `files_state` (`recorded`,
  `truncated`, `not_recorded`) and `changed_files`. Merges ingested before
  this change show `not_recorded`, and no clone is read for them.

