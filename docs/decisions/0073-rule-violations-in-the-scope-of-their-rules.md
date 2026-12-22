# 0073. A rule violation has the scope of the rules it violates

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "Rules and gates in core: decision rules, rule
  versions, evidence rules, disputes (spec)"
  (`sha256:ff33fdc0f3977543635811ce67d16f77a86c547b881da681d2625bae9e267950`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR

## Context

Spec question 0007, item 2: rule violations had scope `team` and went to the
team's deciders, because the decision carrying a rule was not linked to the
gate before phase 5. Spec 04: a rule violation needs a waiver, "supersede the
decision", which the deciders of the decision's scope can sign. Item 8 left
how a `disputed` result shows.

## Decision

- A failed evaluation's item lists in `rules` the known rule versions its
  violations name (`violation.rule`). Its scope is their scope when they
  share one, `team` otherwise (or when it names none); it goes to the deciders
  of every scope among them (team deciders always see it).
- A `disputed` result shows only as its `gate_disputed` conflict, which now
  carries the target; once a trusted evaluation resolves the dispute, a
  `failed` result shows as a rule violation again.

## Alternatives considered

- **One item per violated rule.** Several items for one evaluation, sharing a
  subject; the web keys and the waiver flow are per evaluation today.
- **Recipients of the common scope only.** Initiative deciders would miss a
  violation of their own rule when another scope's rule also fails.

## Consequences

- Initiative deciders see violations of their decisions' rules; the waiver
  (superseding the decision) is signed by someone who sees the item.
- Violations must name their rule version in `rule` for this to work; the
  scanner (task 3) and `agatha_core.rules` both do.
