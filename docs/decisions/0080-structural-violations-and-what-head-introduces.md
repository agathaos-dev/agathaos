# 0080. Structural violations: one per dependency, introduced when the base lacks it

- Status: Proposed
- Date: 2026-10-24
- Source: Agatha session on task "agatha-scan graph and eval: dependency graph
  and structural rules"
  (`sha256:718bb2808265c830e7054a2b695dc056517e63887433215d80c041f1c1d2a6d3`);
  Agatha decision
  `sha256:e5f8da2c375328e9e7555d4ff0d8a3a9f49594d60b3992e25408f7911ddebe6d`,
  recommended alternative 0, waiting for a person's signature

## Context

Spec 05 defines the rules on references (`must_not_depend`: "no reference
from a symbol under `from` to a symbol under `to`"; `only_via`; `layers`: "a
file in layer i references only layers ≥ i"), says `eval` reports the
violations "introduced relative to base", and that violations report anchors
(file, symbol, line) at head and name their rule version in `rule` and their
`kind`. SPEC section 8 gives evidence rules' violations as `{rule, kind,
reason, anchors}` (spec question 0019, items 4 and 5).

What one violation is decides when a gate fails: lines move between base and
head, so they cannot identify a violation, and a reference is too fine (a
file that already depends on a forbidden module calls it twice).

## Decision

The recommended alternative of the proposal, implemented provisionally in
`scanner/src/eval.rs`:

- **Matching.** Each reference has a referencing end (its file and enclosing
  symbol) and a referenced end (the target file or package, and the
  referenced symbol). A path glob matches an end's file, `external:` its
  package names (decision 0077), `symbol:` its symbol. `must_not_depend`:
  `from` matches the referencing end and `to` the referenced one. `only_via`:
  the same, and `via` does not match the referencing end. `layers`: the
  referencing end is first matched by layer i, the referenced one by layer
  j, and j < i; ends outside every layer are free.
- **Inside `to`.** A referencing end that `to` also matches is inside the
  target, and its references never break `must_not_depend` or `only_via`
  (`shop/db/pool.py` may use `shop/db/connection.py` under `only_via shop/**
  -> shop/db/** via shop/repo/**`). Spec question 0022, item 2.
- **One violation per dependency** between the nodes the rule's patterns
  name: the file for a path glob, `external:<name>` for a package (the name
  the pattern matched), `symbol:<symbol>` for a symbol glob. Its identity is
  (rule version, `from`, `to`, and the layer indexes for `layers`); every
  reference of that dependency belongs to it.
- **Introduced.** A head violation is reported when the base has none with
  the same identity. Moving a call inside a file, or calling another function
  of a module the file already wrongly depends on, is not new; a new file
  that depends on the target is.
- **Form.** `{rule, kind, reason: "reference", from, to, references,
  anchors}` plus `from_layer` and `to_layer` for `layers`. Anchors, at head:
  a `file` anchor for the referencing file of the first reference (by
  position), with `line` (1-based) as an extra field, then a `symbol` anchor
  for each referenced symbol, sorted.

## Alternatives considered

The other alternatives of the proposal:

- **One violation per symbol edge** (enclosing definition -> referenced
  symbol): a new call site in another function, or to another function of
  an already forbidden module, fails the gate; a refactor that moves code
  between functions fails too.
- **One violation per reference**, compared with the base by counts per
  (rule, file, referenced symbol): any added reference fails, including a
  second call to an already forbidden function; anchors list every line.

## Consequences

- A rule signed while the code already breaks it only fails PRs that add new
  dependencies (spec question 0022, item 3).
- The violations are deterministic functions of the two indexes and the
  rules, so a re-evaluation with the same inputs gives the same bytes; the
  dispute question is whether those inputs are the same (spec question 0021).
- The inbox (decision 0073) reads `rule`; the web (task 6) can show `from`, `to`
  and the anchors' lines.
