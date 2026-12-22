# 0097. Rules on the alternatives of a decision

- Status: Accepted
- Date: 2026-10-25
- Source: spec question 0026, item 1, answered by the maintainer on 2026-10-24
  (option B); Agatha session on task "Spec answers 1: rules and gate
  configuration (SQ 0018, 0025, 0026.1)"
  (`sha256:0e4b0f3dce293910c5500c1b1424fb7d49f34bb286e7e89ceafb787534d8fc38`)

## Context

A `decision.proposed` could carry one rule, `data.rule`, in force whatever
alternative was signed: a decision "enforce it / do not enforce it" signed
with "do not enforce it" enforced the rule. The maintainer chose option B: each
alternative may carry a rule, and the signed alternative's rule is the one in
force. The existing form stays valid and means "the same rule whatever the
choice": agathaOS's three signed rule decisions keep their signatures and their
rule versions.

Alternatives were already strings or objects. The objects in use, in specs 04
and the tests, are `{"id": ..., "title": ...}`, and `choice` names an
alternative by index, by its text (a string alternative) or by its `id`.

## Decision

- **Form.** An alternative given as an object MAY carry `rule`, a rule object:
  `{"id": "strict", "title": "Core never imports the node", "rule": {...}}`.
  `title` and `id` keep their meaning; neither is required by the format. A
  string alternative carries no rule.
- **Both forms.** A `decision.proposed` with `data.rule` and an alternative
  with `rule` is invalid on receipt (`data_invalid`, "alternatives.N.rule: not
  with data.rule, the rule of every alternative"). One form per decision keeps
  one reading of each signature.
- **Version.** Still the id of the `decision.proposed`. A decision is signed
  once and replaced by a new decision, so a version names one rule once it is
  signed. `gate.configured.rules` and `rule_versions` stay lists of event ids.
- **The rule of a signed decision.** `data.rule`, or the `rule` of the
  alternative its `choice` names (`agatha_core.projection.decision_rule`). An
  alternative without rule enforces nothing: that is how a decision declines a
  rule now.
- **Concurrent signatures** (spec question 0018, item 1). A decision
  conflicted between signatures only keeps its rule in force when the
  alternatives they choose carry the same rule (canonical JSON). With
  `data.rule` they always do. When they differ, or one of them has none,
  nothing is in force until a supersession resolves the conflict; then, as for
  any signed decision, the choice of the last signature in canonical order
  decides.
- **State.** `rules.<version>` is listed for every decision that carries a
  rule in either form. For rules on alternatives, `rule` is the chosen
  alternative's (or the one concurrent signatures agree on) and is absent while
  nothing is chosen, when the chosen alternative has none, or when concurrent
  signatures disagree. The decision's `alternatives` show every alternative's
  rule as proposed.
- **Tools.** `agatha_propose_decision` takes alternatives that are strings or
  objects with `title` and an optional `rule`; the top-level `rule` stays. It
  checks the data with core's model before emitting (a proposal queued while
  the daemon is down is not checked otherwise). Agents still only propose
  (invariant 5).
- **Web.** The Decision view and the inbox show each alternative's rule. A new
  decision drafted to supersede one keeps `data.rule`, and keeps the rule of
  each alternative whose title it keeps.

## Alternatives considered

- **Objects with `text` instead of `title`.** The brief suggested `text`;
  `title` was already the field the web, the specs and the tests used.
- **An alternative's rule overrides `data.rule`.** Allowing both forms, with
  the alternative's rule winning and the others falling back to `data.rule`,
  leaves no way to decline the rule but rejecting the decision, the problem
  option B solves, and gives two readings of one event.
- **One version per alternative** (`<proposal id>#<n>`). Gates would list
  strings that are not event ids, and `reference_unknown` would need a second
  form. A decision is signed once, so the proposal id already names one rule.
- **Disagreeing concurrent signatures enforce both rules.** Stricter, but a
  version would map to two rules, and `rules_in_force` returns one rule per
  version. The conflict is visible in the inbox and a supersession resolves it.

## Consequences

- A rule decision can now be declined by signing an alternative without rule;
  rejecting it still works. Existing decisions and their versions are
  unchanged.
- A version may have no `rule` in the State yet; readers (the node's views, the
  web) handle its absence.
- `PROJECTION_VERSION` is 7; stored projections are rebuilt.
