# 0022. Structural rule evaluation: the base as an input, overlapping patterns, violations already there

- Status: Resolved
- Found in: phase 5, `agatha-scan graph` and `agatha-scan eval`
  (decisions 0077 to 0080)
- Pinned by:
  - `scanner/src/eval.rs` tests
    (`output_names_commits_hashes_and_sorts_everything`,
    `only_via_reports_access_outside_via_and_allows_via_and_the_target_itself`,
    `violations_already_in_the_base_are_not_reported`);
  - `scanner/tests/rules.rs` (`python_fixture_each_rule_kind_detects_its_violation`,
    `typescript_fixture_each_rule_kind_detects_its_violation`).

SPEC section 8: a `gate.evaluated` MUST include `commit`, `scanner_version`,
`index_hash` and `rule_versions`; two evaluations of the same gate, target and
those four with different results are disputed. Spec 05: `eval` "evaluates
rules on the head graph, reports violations introduced relative to base", and
gives the rule semantics on references.

## Ambiguities and the reading implemented

1. **The base is not among the dispute inputs.** The violations depend on the
   base commit and its index, but `gate.evaluated` records only `commit` (the
   head) and one `index_hash`. Two honest evaluations of the same PR head,
   one before and one after the PR's base moved, can differ and would be
   disputed. Implemented: `eval` prints `index_hash` = `sha256` of
   `<base hash>\n<head hash>\n` (the head's hash without a base), plus `base`,
   `base_index_hash` and `head_index_hash`, and the node writes `index_hash`
   (decision 0079). Proposal: either keep this reading and say so in SPEC
   section 8, or add optional `base` and `base_index_hash` to `gate.evaluated`
   and to the dispute inputs (catalog and vectors).
2. **Overlapping patterns.** Read literally, `only_via src/** -> src/db/** via
   src/repo/**` is broken by `src/db/pool.py` using `src/db/connection.py`
   (both under `src/**`), and `must_not_depend src/** -> src/legacy/**` by
   `src/legacy` using itself. Implemented: a referencing end that `to` also
   matches is inside the target and never breaks `must_not_depend` or
   `only_via`; references inside one file are never dependencies (decision
   0080). `layers` has no such case (a file has one layer, the first that
   matches).
3. **Violations already in the base.** A rule signed while the code breaks it
   never fails for those violations, and a gate whose target has no natural
   base (a task's `close`, a `deploy`) has nothing to compare with.
   Implemented: `--base` is optional, and without it every violation at head
   counts. Proposal: PR gates (`merge`) compare with the PR's base; `close`
   and `deploy` evaluate without a base, so the code they ship holds every
   rule. To be settled with task 5.
4. **The scanner's violation form.** Item 5 of question 0019 proposes that
   every violation names `rule`. The scanner's also carry `kind`, `reason:
   "reference"` (or `invalid_rule`), `from`, `to`, `references`,
   `from_layer`/`to_layer` for `layers`, and a `file` anchor with an extra
   `line` field (1-based), which the catalog's anchors allow but do not name.
   Proposal: appendix A lists these fields, and section 7 allows `line` on
   `file` anchors.
5. **Text that is not NFC.** The canonical form refuses non-NFC text, and the
   scanner copies paths and SCIP symbols into anchors as they are. A file
   named in NFD (macOS can create them) would make the `gate.evaluated`
   invalid. Implemented: nothing; no test covers it. Proposal: the scanner
   refuses such paths with a clear error, or normalizes them and says so.
6. **External names depend on the environment.** `external:<pkg>` matches the
   names the indexers give, and scip-python names a package that is not
   installed differently or not at all (question 0021). A node without the
   repository's dependencies installed can miss an `external:` violation.
   Proposal: as 0021 item 3, the Action installs the locked dependencies
   before indexing when a rule uses `external:`.
7. **`symbol:` on files read by the fallback.** The tree-sitter fallback
   (decision 0078) records imports only, at the module symbol: a `symbol:`
   pattern on the referencing side never matches inside such a file, and on
   the referenced side matches the target's path symbol, not its functions.
   Implemented as said; documented in decision 0078.

## Proposed SPEC wording

- Section 8, after "Gate evaluations": "A structural evaluation compares the
  head with a base; its `index_hash` covers both indexes" (item 1, first
  option).
- Appendix A, "Rules": the matching of item 2, and the violation fields of
  item 4.

## Proposed vectors

- Item 1, second option: two `gate.evaluated` with the same head and
  different `base` are not disputed.

## Resolution

Answered by the maintainer on 2026-10-24. Applied in PR #42, "Spec answers 2:
gate evaluations and disputes" (decisions 0100 and 0102):

1. **The base.** Optional `base` in `gate.evaluated`, part of the dispute
   inputs. Vector: `dispute_inputs` (same head, another base, not disputed).
2. **Overlapping patterns.** As decision 0080; documented in spec 05.
3. **Violations already there.** A `merge` gate compares the PR's head with
   its merge base; `close` and `deploy` gates evaluate without a base, so
   every violation at the commit counts. A structural rule the code already
   breaks belongs only in merge gates until it is fixed.
4. **The violation form.** Appendix A lists the scanner's fields (`rule`,
   `kind`, `reason`, `from`, `to`, `references`, `from_layer`, `to_layer`).
   `line` on `file` anchors is left for spec answers 3.
6. **External names.** The Action installs the locked dependencies before
   indexing (as 0021, item 3).
7. **`symbol:` on fallback files.** As decision 0078; documented in spec 05.

Items 4 (`line`) and 5 answered by the maintainer on 2026-10-24 and applied in PR
#43, "Spec answers 3: evidence rules and SARIF" (decision 0104):

4. **`line`.** `file` and `symbol` anchors may carry `line`, an integer ≥ 1
   (SPEC section 7, catalog `anchors_optional`). Structural vectors:
   `anchors_with_lines` (valid), `file_anchor_with_line_zero` and
   `evidence_ref_with_line_zero` (invalid).
5. **Text that is not NFC.** The scanner refuses a path or symbol that is not
   in NFC, naming the file, when it writes an index and when it loads one; it
   never normalizes them. Tests: `normalize::tests::paths_and_symbols_not_in_nfc_are_refused_naming_the_file`
   and `tests/cli.rs::graph_refuses_an_index_with_a_path_not_in_nfc`.
