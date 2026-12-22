# 0083. `agatha ingest sarif`: dedupe ref, raw SARIF in separable content, no artifact polling yet

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "SARIF: normalize and ingest analysis evidence;
  threshold" (`sha256:c0ffd78d4891152ce21610c70aa4a51758a456ee1c5a9036617cc2e8624a4859`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR

## Context

The phase 5 plan: `agatha ingest sarif --file F --repo R --commit SHA`
emits `evidence.recorded` of kind `analysis` with `refs` to the CI run. The
raw SARIF goes to separable content, encrypted (decision 0047), and never into
the event. Running it twice emits nothing new.

Constraints found:

- **SPEC appendix A.** Ingested evidence carries `repo` and `ref`, and
  `(type, kind, repo, ref)` identifies the fact. Only CI's `ref` is defined
  (`<run id>/<attempt>`). One run can produce several SARIF files.
- **Plaintext limit.** Separable content holds a canonical JSON plaintext of at
  most 32 KiB, with strings in NFC (SPEC section 3).
- **Size of real SARIF.** Real SARIF is often larger than 32 KiB: Semgrep
  writes every rule's help text. It holds code snippets, and its text need not
  be NFC.
- **Scope.** A content scope is the team or an initiative. The State has no map
  from a commit to its tasks, and building one in the node would recompute
  state (invariant 1).

## Decision

- **Command.** The full form is:

  ```
  agatha ingest sarif --file F --repo R --commit SHA [--run ID] [--task T]
      [--baseline FILE] [--source NAME] [--scanner PATH]
  ```

  It runs `agatha-scan sarif` (decisions 0081 and 0082) and emits its payload.
  The binary is `--scanner`, else `$AGATHA_SCAN`, else `agatha-scan` on PATH
  (`agatha_node.scanner`, for task 5 to reuse). A scanner error fails the command
  with the scanner's message (exit 1), and a missing scanner is a usage error
  (exit 2).
- **Event.**
  - `evidence.recorded`, signed by this node as `system` with `source`
    `sarif`.
  - The data is the payload plus `ref` = `<commit>/sha256:<hex of SHA-256 of
    the raw file>`.
  - With `--run`, a `ci` anchor (`github-actions`, the run id) comes first in
    `refs`.
  - With `--task`, `task` links the evidence to that task. Without it, the
    evidence reaches tasks and PRs through its commit anchor.
  - Anchors and rule ids whose text is not NFC are left out, with a note.
- **Dedupe.**
  - The same file for the same commit is one fact, whichever node ingests it,
    and a second run emits nothing.
  - Two different files (two analyzers, or a re-run with other rules) are two
    facts. `threshold` reads the latest of a source.
- **Raw SARIF.**
  - The plaintext is `{"kind": "analysis.sarif", "media_type":
    "application/sarif+json", "encoding": "gzip+base64url", "data": ...}`: the
    exact bytes of the file, gzipped, so any SARIF (NFC or not) round-trips
    and more fits under the limit (the fixture's 2,872 bytes pack into 999;
    larger logs repeat more and compress better).
  - It is sealed only when the evidence is new, before the event is emitted,
    as summaries are (decision 0048).
  - Scope: the task's initiative with `--task`; otherwise the `team` scope.
    The team scope has the fewest readers: team-level roles only.
  - It is not recorded (the evidence still is, and the command says why) when:
    - this node has no registered encryption key;
    - its person reads nothing in the scope;
    - the plaintext is over 32 KiB.

    The size limit is spec question 0023.
  - `Content.seal(scope, plaintext)` and `Content.open(fields)` generalize
    the summary code; `SummaryNotRecorded` is now `ContentNotRecorded`.
- **`serve` polling GitHub Actions artifacts: not in this change.**
  - It needs the GitHub artifacts API, checked against its current
    documentation with recorded fixtures, which this task did not record.
  - It needs the artifact name and layout, which task 7 decides when it produces
    the artifacts.
  - The intended shape: during `ingest ci`, for each completed run of a linked
    repository, read the run's artifacts named by the convention task 7 sets. Pass
    each `.sarif` to `Ingestor.analysis` with `run` set.
  - The dedupe `ref` already makes a re-read harmless. Left to task 5 or task 7, with
    its own decision.

## Alternatives considered

- **`ref` = `<run id>/<attempt>`** (spec 05's former example). Two SARIF files
  of one run would collide, and the second would be lost. A local ingestion
  without a run would have no `ref` at all.
- **`ref` with the source.** The raw file's hash already distinguishes
  analyzers. A tool name may contain `/` or spaces.
- **Raw SARIF as `text`.** It would fail on non-NFC strings and fit less under
  the limit (2.9 times less for the fixture).
- **A trimmed SARIF** (results only) when the raw one is too large. That is not
  the raw file, and it is a format of our own to maintain. It is proposed as an
  option in spec question 0023.
- **The scope from the commit's tasks.** That needs commit-to-task links the
  State does not expose; computing them in the node would break invariant 1.
- **Refusing to ingest without an encryption key.** The metrics are what gates
  need. The raw log is supporting detail.

## Consequences

- Acceptance criterion 4 is demonstrated in
  `node/tests/test_sarif.py::test_threshold_evaluates_the_semgrep_evidence_pass_and_fail`.
  The recorded Semgrep log becomes analysis evidence, and `agatha_core.rules`
  evaluates `threshold` gates on it, on the task and on a PR, failing and
  passing.
- The CI node (task 7) needs a registered encryption key and a reader role to keep
  raw SARIF. Without them it still records the metrics.
- `agatha_node.scanner` is where task 5 finds `agatha-scan` for `index` and `eval`.
