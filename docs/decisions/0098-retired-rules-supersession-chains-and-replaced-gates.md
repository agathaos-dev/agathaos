# 0098. Retired rules, gates that follow supersessions, replaced gates, evaluator keys

- Status: Accepted
- Date: 2026-10-25
- Source: spec questions 0018 (items 1 to 4) and 0025 (items 1 to 3), answered
  by the maintainer on 2026-10-24; Agatha session on task "Spec answers 1: rules
  and gate configuration (SQ 0018, 0025, 0026.1)"
  (`sha256:0e4b0f3dce293910c5500c1b1424fb7d49f34bb286e7e89ceafb787534d8fc38`)

## Context

Phase 5 left these readings open: a defined rule could not be taken out of
force; a gate that listed a decision stopped enforcing anything once the
decision was superseded; a gate could not be replaced, so a stale `close` gate
blocked tasks for good; and any string was accepted as a gate evaluator. The maintainer
answered each point. This record says how the answers are built and the
readings this PR had to choose.

## Decision

- **`rule.retired`** (0018, item 2). A person event, `admin` in a scope covering
  the scope of the `rule.defined` it names in `data.rule`. It takes that rule
  out of force for good; the `rule.defined` stays. A decision's version cannot
  be retired (`reference_unknown`): a decision is superseded. A second
  retirement with the first in its causal history is invalid
  (`already_retired`, like `already_revoked` for keys); two concurrent ones are
  both valid, and `rules.<version>.retired_by` names the first in canonical
  order. `agatha rule retire <version>` drafts it for the passkey.
- **Gates follow supersessions** (0018, item 3). For each version a gate lists,
  the projection follows `superseded_by` while the decision has one, and the
  gate enforces the rule in force of the decision at the end, under that
  decision's version. A replacement without a rule in force enforces nothing in
  that slot. A cycle of supersessions (possible with concurrent supersessions)
  enforces nothing. The State shows the result as `gates.<id>.enforces`, sorted;
  `agatha_core.rules.rules_in_force` and the evaluation's `rule_versions` read
  it, so a violation names the replacement's version. `gates.<id>.rules` keeps
  the versions as listed.
- **`gate.configured.replaces`** (0018, item 4; 0025, item 1). Optional, a
  gate in the event's causal history (`reference_unknown`), under the authority
  `gate.configured` already needs (`admin`). The replaced gate counts at no
  point: a task's `done` ignores replaced `close` gates, the inbox shows no rule
  violation or dispute of a replaced gate, no dispute signal is raised for one,
  `agatha gate eval` refuses one and the Action skips it. Its evaluations stay
  valid and its results stay in the State. The State shows `replaces` on the new
  gate and `replaced_by` (the replacing gates, canonical order) on the old one.
  The log accepts a gate replaced twice (concurrent replacements cannot be
  prevented), but the node refuses to draft a replacement of a gate already
  replaced. Replacing a gate with one without rules retires it, so `agatha gate
  configure --replaces G` needs no `--rule`; the web's "Configure a new gate
  from this one" becomes "Replace this gate".
- **A conflicted decision's rule** (0018, item 1): see decision 0097.
- **Evaluator keys** (0025, item 3). Every entry of `gate.configured.evaluators`
  names a `node` key registered with a `node` in the gate's causal history
  (`reference_unknown`). Revocation is not checked: revoking a key does not
  invalidate earlier events (SPEC section 4), and the views mark a revoked
  evaluator. agathaOS's gate lists `k_ci`, registered before it: still valid.
- **Which versions a gate may list** (0025, item 2). SPEC stays permissive: a
  version in the causal history. Spec 05 states the node's policy: a version in
  force, or one that may come into force (a proposed decision, an unsigned rule
  draft); one out of force for good is refused: a retired rule, a rejected or
  superseded decision, a decision signed with an alternative without rule. The
  Settings form keeps offering the rules in force only.

## Alternatives considered

- **Retiring a rule only by not listing it.** A rule would stay "in force" in
  the State forever, and every gate listing it would need a replacement.
- **Gates enforce the listed version only** (the phase 5 reading). Superseding
  a rule decision silently removed its rule from every gate until an admin
  configured new ones.
- **`gates.<id>.enforces` computed outside the State.** It would be one more
  reading of the State that each consumer redoes; in the State, the vectors pin
  it.
- **Refusing a second replacement in the log** (`gate_replaced`). Concurrent
  replacements are possible anyway, so the State needs a list; a new reason
  code buys nothing the node's draft check does not.

## Consequences

- Superseding a rule decision updates every gate that lists it, without a new
  gate configuration; superseding it with a decision without rule removes the
  rule from those gates.
- A stale gate is retired by replacing it, for example with a gate without
  rules. agathaOS's close gate can be configured and replaced later.
- A gate can no longer name a key nobody registered; the node already refused
  it, the log now does too.
- Open: who evaluates close gates (spec question 0026, item 4, phase 6).
