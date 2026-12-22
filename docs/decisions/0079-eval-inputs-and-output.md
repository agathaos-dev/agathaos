# 0079. agatha-scan eval: indexes per commit, rules by version, canonical output

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "agatha-scan graph and eval: dependency graph
  and structural rules"
  (`sha256:718bb2808265c830e7054a2b695dc056517e63887433215d80c041f1c1d2a6d3`).
  For review in the task 3 pull request; the open points are spec question 0022.

## Context

Spec 05: `agatha-scan eval --index DIR --rules rules.json --base SHA --head
SHA` "evaluates rules on the head graph, reports violations introduced
relative to base". The node (task 5) then calls `agatha_core.rules.evaluate(doc,
gate, target, scanned)`, which evaluates `requires_evidence` and `threshold`
and adds the scanner's violations, and emits `gate.evaluated` with `commit`,
`scanner_version`, `index_hash`, `rule_versions`, `result` and `violations`
(SPEC section 8). An index directory (decision 0076) holds `index.scip` and
`index.hash` and does not record its commit. Anchors need a `repo` (SPEC
section 7), which the index does not know either.

## Decision

**Inputs.**

- `--index DIR` is a directory with one index directory per commit, named by
  the full commit id: what `agatha-scan index --commit C --out DIR/C` writes,
  and the layout the Action caches (task 7). `eval` reads `DIR/<head>` and
  `DIR/<base>`, and checks each `index.hash` against its `index.scip`.
- `--head` and `--base` are full commit ids (40 or 64 hexadecimal digits),
  since there is no checkout to resolve a short one and anchors need the full
  id. `--base` is optional: without it every violation at head counts.
- `--repo` names the repository of the anchors (`github.com/org/api`, checked
  as SPEC section 7 writes repos).
- `--rules` is a JSON object from rule version to rule, the shape
  `agatha_core.rules.rules_in_force(doc, gate)` returns, so the node writes
  that result as is.

**Rules.** `must_not_depend`, `only_via` and `layers` are evaluated (decision
0080 says what a violation is). Every other rule (`requires_evidence`,
`threshold`, an unknown kind, a rule without `kind`) is core's: it is listed
in `ignored` as `{rule, kind?}`, and a note on stderr says so; core gives the
unknown ones `invalid_rule`. A structural rule without the fields of its kind
(a missing or non-string pattern, an empty `external:` or `symbol:`, an
absolute path glob, an empty `order`) gives `{rule, kind, reason:
"invalid_rule", anchors: []}`, whatever the base, with the cause on stderr:
a broken rule blocks instead of passing silently, as spec 05 asks.

**Output** (stdout, canonical JSON and a newline): `head`, `head_index_hash`,
`base` and `base_index_hash` (with a base), `index_hash`, `repo`,
`scanner_version`, `rule_versions` (the structural versions evaluated,
sorted), `ignored`, `result` (`passed` or `failed`) and `violations` sorted
by canonical form. `index_hash` is the head index's hash without a base, and
with one `sha256` of the line `<base hash>\n<head hash>\n`, so that two
evaluations of the same head against different bases do not share dispute
inputs (spec question 0022, item 1).

**Exit codes.** 0 whether the rules pass or fail (the result is in the
output, which the node needs either way), 1 for an error, 2 for a usage
error.

## Alternatives considered

- **`--base-index DIR --head-index DIR`**: explicit, but not the command line
  of spec 05, and `--base`/`--head` would still be needed for the output and
  the anchors.
- **A list of rules without versions** (the task 2 fixture format): violations
  must name their rule version, so the versions have to come in.
- **Exit 1 when the gate fails**: mixes a failed rule with a broken run; the
  Action decides from `result` after signing `gate.evaluated` (task 7).
- **The head index's hash as `index_hash` in every case**: the base changes
  the result, and two honest evaluations with different bases would dispute.

## Consequences

- The node writes `gate.evaluated.index_hash` from `eval`'s `index_hash`, and
  `rule_versions` from core's `evaluate` (every version in force, not only
  the structural ones).
- `eval` needs no checkout and no network; the Action can restore both
  indexes from its cache.
- An index directory with the wrong name gives a wrong evaluation: the index
  does not record its commit.
