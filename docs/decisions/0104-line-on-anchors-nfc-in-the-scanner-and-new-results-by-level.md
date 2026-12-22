# 0104. `line` on anchors, NFC in the scanner, new results by level

- Status: Accepted
- Date: 2026-10-25
- Source: the maintainer's answers of 2026-10-24 to spec questions 0019 (item 6),
  0022 (items 4 and 5) and 0023 (item 4); Agatha session on task "Spec answers
  3: evidence rules and SARIF"
  (`sha256:f72fdfc12c964f421fa40176b1b678f9b33c0a1cf90dd82a9ea681924811d746`)

## Context

SARIF ingestion and the scanner's violations add `line` to `file` anchors; the
catalog listed only `repo, path, commit`, and the models accepted the extra
field untyped. The scanner copied paths and SCIP symbols into anchors as they
were, and the canonical form refuses text that is not in Unicode NFC, so a file
named in NFD (macOS can create them) would make a `gate.evaluated` invalid.
`threshold` read `new` and the four SARIF levels, so "no new errors" could not
be said.

## Decision

- **`line`.** `file` and `symbol` anchors MAY carry `line`, the 1-based line
  observed, an integer ≥ 1 (SPEC section 7). The catalog lists it in a new
  `anchors_optional`. It is checked on receipt (step 3) by
  `models.anchor_problem`, over `data.anchors` and an evidence's `data.refs`,
  with a message of its own (`anchors.0: line must be an integer of at least
  1`); the reference implementation mirrors it and the structural vectors pin
  both cases. `line` on another anchor kind is an ordinary extra field.
- **NFC in the scanner.** `agatha-scan index` refuses an index whose document
  path or symbol is not in NFC, with an error that names the file;
  `agatha-scan graph` and `eval` refuse such an index when they load it (one
  written before the check, or by another tool). Nothing is normalized. The
  check uses the `unicode-normalization` crate, pinned to 0.1.25 (2025-10-30,
  MIT OR Apache-2.0); 0.1.26 (2026-10-16) adds the Unicode-3.0 license to its
  tables. SARIF anchors and rule ids that are not NFC are still left out by the
  node with a note (decision 0083).
- **New results by level.** Analysis evidence MAY carry `new_counts`, the new
  results by SARIF level, an object of the form of `counts` (SPEC section 6).
  `agatha-scan sarif` writes it whenever it knows `new`, so its levels add up to
  `new`. `threshold` reads it with the metric `new.<level>` (`new.error` for "no
  new errors"); an analysis without `new_counts` gives `missing`. Coverage waits
  for a SonarQube ingestion (0019 item 6).

## Alternatives considered

- **Type `line` in the pydantic anchor models.** The error would be pydantic's,
  with the union's discriminator in its location (`anchors.0.file.line: Input
  should be greater than or equal to 1`), which the reference implementation
  would have to imitate.
- **Normalize paths to NFC in the scanner.** The anchors would name a path that
  is not the one on disk, and nobody would know.
- **`new_error`, or a field `new: true` on `threshold`.** `new.<level>` keeps
  `metric` one string and reads as "that level of the new results"; a field
  would make `metric: "new"` ambiguous.

## Consequences

- Events with `line: 0` or a non-integer `line` on a `file` or `symbol` anchor
  are invalid. The agathaOS log has none.
- A repository with a file named in NFD cannot be indexed until the file is
  renamed; the error says which file.
- The scanner's golden SARIF payload gains `new_counts`.
