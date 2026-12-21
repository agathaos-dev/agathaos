# 0090. Agents propose decisions that carry a rule: `rule` on `agatha_propose_decision`

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "GitHub Action and dogfood rules on agathaOS;
  phase 5 report"
  (`sha256:72c0d987038025f930d70dcb4640feac5dadf2504defae602d6eb7d153a57877`),
  phase 5 plan approved by Luis Fuentes on 2026-10-24; for review in its PR

## Context

SPEC section 8 lets a `decision.proposed` carry `data.rule`. Its version is the
proposal's id, and it is in force while the decision is (decision 0069). The
phase 5 plan has Luis sign decisions carrying agathaOS's first rules, so that
the Decision view shows each rule with the gate evaluations of its violations
(decision 0088). No tool could propose such a decision:

- `agatha_propose_decision` (MCP) took a subject, alternatives, a recommended
  alternative, a scope and files;
- the CLI drafts `decision.proposed` only as part of `decision supersede
  --subject`, without a rule;
- the web proposes no decisions.

A decision carries one rule (`data.rule` is an object), so three rules need
three decisions.

## Decision

- `agatha_propose_decision` takes an optional `rule`, a JSON object. The node
  puts it in `data.rule` as given.
- The node refuses a rule whose `kind` is not one the scanner or core evaluates
  (`must_not_depend`, `only_via`, `layers`, `requires_evidence`, `threshold`),
  with the message of `agatha rule define`. The check lives in
  `agatha_node.gates.check_rule_kind`, used by both.
- A decision without `rule` has no `rule` field, as before.

An agent only proposes. The rule is enforced once a person signs the decision
with a passkey and an admin lists its version in a gate (invariants 4 and 5).

## Alternatives considered

- **`agatha decision propose --rule` on the CLI.** It is a person draft: Luis
  would sign the proposal and then its signature, two passkey signatures per
  rule. Agents propose architecture decisions through MCP (`CLAUDE.md`, "Working
  with Agatha in this repo"). The CLI command can follow if people need it.
- **`agatha rule define` instead of decisions.** It needs no change, but a
  `rule.defined` has no alternatives, no rationale and no Decision view. The
  plan chose rules carried by decisions (decision 0013).
- **A list of rules per decision.** It is a change to SPEC section 8 and the
  catalog, and needs Luis's approval (invariant 6).

## Consequences

- After this change reaches the runtime checkout and a new agent session
  starts, an agent can propose agathaOS's three rules, one decision each
  (`docs/dogfood/gates.md`, added by phase 5 T7).
- Each rule is superseded on its own: a new decision with another rule, or none.
