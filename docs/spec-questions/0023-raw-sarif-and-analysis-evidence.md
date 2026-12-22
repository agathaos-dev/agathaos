# 0023. Raw SARIF in separable content, the `ref` and anchors of analysis evidence, and `new`

- Status: Resolved
- Found in: phase 5, SARIF ingestion (decisions 0081, 0082 and 0083)
- Pinned by:
  - `node/tests/test_sarif.py` (ingestion, content, `threshold` on the evidence);
  - `scanner/tests/sarif.rs` and the unit tests in `scanner/src/sarif.rs`;
  - the recorded Semgrep 1.182.1 fixture, `scanner/tests/fixtures/sarif`.

SPEC section 3 bounds separable content. Section 6 defines analysis evidence,
section 7 lists the anchor fields, and appendix A gives the `ref` of ingested CI
evidence. SARIF ingestion meets each of these at a point the spec does not
settle.

## Ambiguities and the reading implemented

1. **Raw SARIF over 32 KiB.**
   - SPEC section 3 caps a plaintext at 32 KiB. Real SARIF is often larger:
     Semgrep writes every rule's help text, and a registry ruleset has hundreds
     of rules.
   - Implemented: the plaintext holds the gzipped bytes (decision 0083). When
     it is still over the limit, the evidence is emitted without `content` and
     the command says so.
   - Options:
     - (a) a larger limit for some kinds;
     - (b) content in parts: `content` would list several blobs;
     - (c) store a trimmed SARIF (runs, results and the rules they use, without
       help texts) when the raw one does not fit.

   (a) and (b) change SPEC section 3 and the content vectors. (c) is a node
   convention.
2. **Plaintext kinds.**
   - SPEC section 3 gives `session.summary` as an example of `kind`, and `text`
     "for text".
   - Implemented: `analysis.sarif` with `media_type`, `encoding`
     (`gzip+base64url`) and `data`. Nothing in the spec forbids these fields.
   - Proposal: SPEC lists the known kinds and their fields, so another
     implementation can open them.
3. **`ref` of analysis evidence.**
   - Appendix A defines `ref` only for CI (`<run id>/<attempt>`). That form does
     not identify a SARIF file: one run can upload several.
   - Implemented: `<commit>/sha256:<hex of the raw file>`.
   - Proposal: appendix A adds "for analyses, the commit and the SHA-256 of the
     analyzed log".
4. **`line` on file anchors.**
   - SPEC section 7 lists `repo, path, commit` for `file`; the models accept
     extra fields.
   - Implemented: SARIF anchors add `line` (an integer ≥ 1). The scanner's rule
     violations (task 3) will carry lines too ("anchors (file, symbol, line)").
   - Proposal: section 7 gives `file` and `symbol` an optional `line`, an
     integer ≥ 1. This goes with question 0019, item 5.
5. **What `new` is relative to.**
   - SPEC section 6 says "relative to the analyzer's baseline". Semgrep 1.182.1
     writes no `baselineState`, so the scanner can also compare with a baseline
     log of the same analyzer (decision 0082).
   - Proposal: "relative to a baseline: the analyzer's (`baselineState`), or a
     log of the same analyzer on the baseline commit".
6. **Scope of content without a task.**
   - The State does not link a commit to its tasks. The raw SARIF of an
     analysis ingested without `--task` therefore uses the `team` scope: only
     team-level readers can read it.
   - Proposal: the State lists each PR's commits (`prs.<key>.commits`), so that
     CI can pick the initiative of the PR's tasks. That is a projection change,
     with vectors.

## Proposed SPEC wording

- Items 3, 4 and 5 as written above, in appendix A, section 7 and section 6.
- Item 1: the maintainer to choose (a), (b) or (c); (c) needs no SPEC change.

## Proposed vectors

- Item 4: a `file` anchor with `line` is valid; `line: 0` is not.
- Item 6, if adopted: a PR's `commits` in the projection vectors.

## Resolution

Answered by the maintainer on 2026-10-24 and applied in PR #43, "Spec answers 3:
evidence rules and SARIF" (decisions 0104 and 0105):

1. **Option (c).** When the gzipped raw SARIF does not fit, the node stores a
   trimmed SARIF: runs, results and the rules they use, without help texts. If
   that does not fit either, no content is stored. A node convention; SPEC is
   unchanged.
2. **Plaintext kinds.** SPEC section 3 lists `session.summary` (`text`) and
   `analysis.sarif` (`media_type`, `encoding`, `data`).
3. **`ref`.** Appendix A: `<commit>/sha256:<hex of the raw file>`.
4. **`line`.** Optional on `file` and `symbol` anchors, an integer ≥ 1 (SPEC
   section 7, catalog `anchors_optional`); vectors as proposed.
5. **`new`** is relative to a baseline: the analyzer's (`baselineState`), or a
   log of the same analyzer on the baseline commit (SPEC section 6).
6. **`prs.<key>.commits`.** The projection lists each PR's commits; without
   `--task`, the raw SARIF goes to the initiative of the tasks of the commit's
   PRs when they share one. Vectors: `evidence_per_pr_and_workflow`.
