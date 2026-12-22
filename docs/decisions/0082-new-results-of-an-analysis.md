# 0082. `new`: the analyzer's `baselineState`, else a baseline log of the same analyzer

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "SARIF: normalize and ingest analysis evidence;
  threshold" (`sha256:c0ffd78d4891152ce21610c70aa4a51758a456ee1c5a9036617cc2e8624a4859`);
  the task asked to decide and record it

## Context

SPEC section 6 defines `new` as "the number of results that are new relative
to the analyzer's baseline". Decision 0071 and spec 05 read it as the results
whose `baselineState` is `new`. The task allowed a second source: the previous
analysis of the same source and repository, when the node supplies it.

Recorded with Semgrep 1.182.1 (`scanner/tests/fixtures/sarif`):

- Semgrep sets no `baselineState`. With `--baseline-commit` it leaves out the
  base commit's results instead, and the SARIF does not say that it did.
- Without a Semgrep login, every `fingerprints` value is the constant
  `requires login`.

So for Semgrep, the most likely first analyzer, `new` from `baselineState` never
exists.

## Decision

`agatha-scan sarif` takes an optional `--baseline FILE`: a SARIF log of the same
analyzer (same `source`) on the baseline, normally the PR's base commit.
`agatha ingest sarif --baseline FILE` passes it through. `new` is:

1. 0 when no result counts (no result can be new);
2. else, when any counted result has a `baselineState`, the number with `new`.
   `--baseline` is then not used, and the scanner says so;
3. else, with `--baseline`, the number of counted results without a match in
   the baseline:
   - The match key is the rule id, path, `fingerprints`, `partialFingerprints`
     and trimmed snippet. Line numbers are not part of it, so results whose
     lines moved still match.
   - Matching is by multiset: in each group of equal keys, the first results by
     line take the baseline's matches, and the rest are new.
   - If the baseline did not complete, `new` is left out and the scanner says
     so.
4. else left out. A `threshold` on `new` then reports `missing`, and the gate
   fails.

Results marked new come first among the anchors (decision 0081).

## Alternatives considered

- **Only `baselineState`.** This is the literal reading of 0071. `new` would
  never exist for Semgrep, so the rule `new == 0` could never pass.
- **The previous analysis in the log, picked by the node.** The previous
  analysis of a source and repository is whatever ran last on any branch, not
  the PR's base. Its raw SARIF is encrypted, may be suppressed or too large to
  be stored (decision 0083), and is unreadable to nodes that are not readers.
  The result would depend on what a node can decrypt, so two nodes could
  compute different `new` values for the same evidence. The caller knows the
  base commit and can run the analyzer on it; task 7's Action can.
- **Semgrep `--baseline-commit`, with every result counted as new.** The SARIF
  file does not show the mode, so a flag would have to assert it. `counts`
  would then hold only the new results, and rules such as `error <= 0` would
  stop meaning "on the head commit".
- **Fingerprints only.** Semgrep's fingerprints are all the same constant.
- **Line-based matching.** Every edit above a result would make it new.

## Consequences

- `new` is reproducible from the two files.
- Some edits mark a result as new although it was already there. This happens
  when the code on its line changes (the snippet changes) or when the file is
  renamed. A matched result that moved is not new.
- Task 7: run the analyzer on base and head, and ingest head with
  `--baseline base.sarif`.
