# 0085. An evaluation without structural rules runs no scanner and records `none`

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "Gates in the node: gate eval, reverify, rule
  define, gate configure"
  (`sha256:f672f0eb64914e79a3f870ece0d27fcb7973f5144783249bda47d56b7f9ad424`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR.
  The reading is spec question 0024, item 2.

## Context

SPEC section 8 requires every `gate.evaluated` to include `commit`,
`scanner_version`, `index_hash` and `rule_versions`. The catalog types the two
scanner fields as non-empty strings. A gate whose rules in force are all
evidence rules (`requires_evidence`, `threshold`) is evaluated by core on the
State alone. One example is the `close` gate of agathaOS's own team, with
"CI green to close a task". Indexing a commit for such a gate costs a checkout,
the indexers and seconds of work. The index would also put the node's
environment into the dispute inputs (spec question 0021) for rules that never
read it.

## Decision

- When no rule in force on the gate is `must_not_depend`, `only_via` or
  `layers`, the node runs no scanner. It needs no checkout when `--head` is a
  full commit id, and no scanner binary. The evaluation carries
  `scanner_version: "none"` and `index_hash: "none"`
  (`agatha_node.gates.NO_INDEX`).
- `commit` is still the evaluated commit (`--head`, or HEAD of the checkout).
- Two such evaluations of the same gate, target, commit and rule versions
  share their dispute inputs whatever node computed them.

## Alternatives considered

- **Always index.** It is consistent, but it makes evidence-only gates depend
  on the environment and on the indexers. Two honest nodes would then rarely
  share inputs, so a forged evidence result would go undisputed.
- **The scanner's version without an index** (`scanner_version` from
  `agatha-scan --version`, `index_hash: "none"`). It still needs the binary for
  a value that plays no part in the result.
- **Empty strings.** The catalog requires non-empty text.

## Consequences

- The value `none` is a node convention until SPEC names it (spec question
  0024, item 2). A forged evidence result of an evaluation without structural
  rules is disputed by any node's re-run, not only by one with the same
  environment.
