# 0069. A rule's version is the id of the event that carries it; decision rules are in force while signed

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "Rules and gates in core: decision rules, rule
  versions, evidence rules, disputes (spec)"
  (`sha256:ff33fdc0f3977543635811ce67d16f77a86c547b881da681d2625bae9e267950`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR

## Context

Spec 04 lets a `decision.proposed` carry `rule` and says the projection treats
it as defined once the decision is signed; spec 05 says every rule's version is
"the id of the event that defined it", without saying whether that is the
proposal or the signature, and `gate.configured.rules` was a list with
unspecified items (spec question 0011, item 4, deferred to phase 5). Core only
projected `rule.defined`. The maintainer approved in the phase 5 plan: the version of a
decision's rule is the id of its proposal; a rule is in force once its decision
is signed and stops being in force when a new decision supersedes it; a gate
lists rule versions.

## Decision

- **Version.** The id of the `rule.defined`, or of the `decision.proposed` that
  carries the rule (SPEC section 8, "Rules"). A decision's rule never changes:
  a different rule is a new decision, which supersedes the old one and is
  another version. The node's Decision view already looks for the decision id
  in `gate.configured.rules`, so it keeps working.
- **In force.** A defined rule from its definition (no event retires it yet,
  spec question 0018). A decision's rule while the decision's state is
  `signed`, which includes a decision waiting for its replacement
  (`pending_by`): not while proposed, rejected, conflicted or superseded.
- **State.** `rules.<version>` = `{rule, scope, origin, in_force}` with
  `origin` `rule.defined` or `decision.proposed`; every decision that carries
  a rule is listed, in force or not, so the web can show rules by decision.
- **Structure.** `decision.proposed.rule` is typed as an object when present;
  its content is not checked structurally (a malformed rule fails the gate,
  decision 0070). `gate.configured.rules` is a list of event ids.
- **Authority.** Each entry of `gate.configured.rules` must be a rule version
  in the gate's causal history (`reference_unknown`): a `rule.defined`, or a
  `decision.proposed` that carries a rule. A gate may list a decision not yet
  signed; it enforces it once signed.
- `agatha_core.rules.rules_in_force(doc, gate)`: the versions a gate lists that
  are in force, sorted. `projection_version` is 6.

## Alternatives considered

- **Version = the signature's id.** Each re-signature (after a conflict) would
  make a new version of the same rule, and a gate configured before the
  signature could not name it.
- **A conflicted decision's rule in force** (it has a signature). Rejected for
  now: a signature concurrent with a rejection is not a settled decision.
  Open in spec question 0018.
- **List only rules in force in `rules`.** Simpler, but the web could not show
  a proposed decision's rule or why a superseded rule no longer applies.

## Consequences

- Task 5 (`agatha gate eval`) takes the rules and versions from `rules_in_force`; task 6
  shows `rules` by decision with `in_force`; task 7's agathaOS rules are carried by
  one signed decision and a gate that lists its id.
- Changing a rule means a new decision that supersedes the old one, and a
  gate that lists the new version: a gate does not follow a supersession by
  itself (spec question 0018).
- `rule.defined` rules cannot be retired yet (spec question 0018).
