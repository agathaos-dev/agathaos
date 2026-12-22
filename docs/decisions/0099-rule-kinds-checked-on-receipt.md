# 0099. The fields of known rule kinds are checked on receipt

- Status: Accepted
- Date: 2026-10-25
- Source: spec question 0018, item 5, answered by the maintainer on 2026-10-24;
  Agatha session on task "Spec answers 1: rules and gate configuration (SQ
  0018, 0025, 0026.1)"
  (`sha256:0e4b0f3dce293910c5500c1b1424fb7d49f34bb286e7e89ceafb787534d8fc38`)

## Context

Only `decision.proposed.rule` being an object was checked. A rule with a typo
in a field was valid and failed every gate that enforced it (`invalid_rule`,
decision 0070). The maintainer answered: check the fields of each known kind when the
decision is proposed and on `rule.defined`; a malformed known kind makes the
event invalid; an unknown kind stays valid and the gates that enforce it
report it as unknown, for forward compatibility.

## Decision

- **Catalog.** A `rules` section lists the known kinds and the fields each
  requires (`must_not_depend`, `only_via`, `layers`, `requires_evidence`,
  `threshold`), like `anchors`, and the enum `rule.op` lists the comparison
  operators. SPEC section 8 gives the field types: patterns, `result` and
  `source` are non-empty strings; `order` a non-empty list of them;
  `evidence_kind` an `evidence.kind`; `metric` `new` or an `analysis.level`;
  `op` a `rule.op`; `value` an integer. Other fields are allowed.
- **Where.** Step 3 of the structural check, for `rule.defined`, for
  `decision.proposed.rule` and for each alternative's `rule`
  (`agatha_core.models.rule_problem`, through the payload models, so drafts,
  the store and the MCP tool share it). A rule must have a `kind`, a non-empty
  string (SPEC already said a rule is an object with a `kind`). Pattern syntax
  is not checked here: the scanner reports a pattern it cannot parse as
  `invalid_rule`.
- **Messages.** Stable and implementation-neutral, for the vectors: `data
  invalid: rule: to is missing`, `data invalid: alternatives.1.rule: op must be
  one of <, <=, ==, !=, >=, >`. The reference implementation checks rules too,
  and `structural.json` has well-formed, unknown-kind, per-alternative and
  malformed cases.
- **Unknown kinds.** Valid in the log. A gate that enforces one reports a
  violation with `reason` `unknown_kind`, so the gate fails until a node that
  knows the kind evaluates it: a rule nobody can evaluate blocks instead of
  passing silently. Nodes and CI running another version see the same reason,
  not a broken rule.
- **`invalid_rule` stays** for a rule of a known kind without its fields in an
  event stored before this check; core and the scanner keep reporting it.
- **The node still refuses to draft an unknown kind** (`agatha rule define`,
  `agatha_propose_decision`): a typo would otherwise make every evaluation
  fail. The log stays open to kinds a later version adds.

## Alternatives considered

- **A catalog enum `rule.kind` that rejects unknown kinds** (the question's
  first proposal). A log written by a newer node would have invalid events for
  an older one.
- **An unknown kind passes the gate.** Forward compatible, but a rule could be
  bypassed by a node too old to read it; the evaluator's version shows in the
  evaluation, and an upgrade fixes the failure.
- **Field types in the catalog.** The catalog types nothing else; SPEC text
  types the other fields too.

## Consequences

- A typo in a rule's fields is refused when the decision or definition is
  received, not found later by every gate that enforces it.
- An implementation that adds a rule kind updates the catalog's `rules`, SPEC
  section 8 and the vectors; older nodes keep accepting events that carry it.
- `invalid_rule` remains only for events stored before this change.
