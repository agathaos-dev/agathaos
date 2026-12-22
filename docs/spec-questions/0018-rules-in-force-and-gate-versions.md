# 0018. Rules in force and the versions a gate lists: conflicted decisions, retiring rules and gates

- Status: Resolved
- Found in: phase 5 (rules and gates in core, decision 0069)
- Pinned by: `core/tests/test_rules.py` (rules in force, gate rules),
  `spec/vectors/projection/decision_rule_versions.json`,
  `spec/vectors/projection/gate_rule_versions.json`

SPEC section 8 ("Rules") now says a rule's version is the id of the event that
carries it, that a decision's rule is in force while the decision is signed and
in force, and that `gate.configured.rules` lists rule versions. These points are
left open.

## Ambiguities and the reading implemented

1. **A conflicted decision's rule.** A signature concurrent with another
   signature or with a rejection leaves the decision `conflicted`. The rule does
   not depend on the alternative chosen, so two concurrent signatures agree on
   it. Implemented: in force only while the decision is `signed`; a conflicted
   decision enforces nothing until a supersession resolves it. Proposal: in
   force while conflicted when every transition in the conflict is a signature.
2. **Retiring a defined rule.** No event takes a `rule.defined` out of force.
   Implemented: in force for good; a gate stops enforcing it only by not listing
   it. Proposal: `rule.retired` (person, `admin`, `data.rule`), or define rules
   only through decisions.
3. **A gate does not follow a supersession.** A gate that lists decision A
   enforces nothing from A once B supersedes it, and B's rule only once a gate
   lists B. Implemented: explicit versions only, as approved. Proposal: a gate
   listing a decision also enforces the rule of the decision that replaces it
   (`superseded_by`, recursively), unless the replacement carries no rule.
4. **Reconfiguring or retiring a gate.** Each `gate.configured` creates a new
   gate; nothing replaces or retires one, and every `close` gate must pass for
   a task to be done. `agatha gate configure` (task 5) needs a way to change a
   gate's rules. Proposal: optional `gate.configured.replaces` (a gate id in
   the causal history, `admin`), the replaced gate no longer counting.
5. **A rule's content.** Only `decision.proposed.rule` being an object is
   checked; a rule with an unknown kind or missing fields is valid and fails
   the gates that enforce it (`invalid_rule`, decision 0070). Proposal: catalog
   enum `rule.kind` and the fields of each kind checked structurally (a
   malformed rule would then make its decision invalid).

## Proposed SPEC wording

- Section 8, "Rules" (item 1): "A decision's rule is also in force while the
  decision is conflicted between signatures only."
- Section 6 and catalog (item 2): `rule.retired`; (item 4):
  `gate.configured.replaces`; each with authority in section 9.

## Proposed vectors

- Item 1: `decision_rule_versions` gains two concurrent signatures.
- Items 2 and 4: a retired rule and a replaced gate, each no longer enforced.

## Resolution

Resolved by the maintainer on 2026-10-24, in PR #41, "Spec answers 1: rules and
gate configuration":

1. **A conflicted decision's rule.** In force while the decision is
   `conflicted` between signatures only; not when the conflict involves a
   rejection (or a supersession). With rules on alternatives (0026, item 1),
   concurrent signatures keep a rule in force only when their alternatives carry
   the same rule (decision 0097). Vector: `decision_rule_versions`,
   `rules_on_alternatives`.
2. **Retiring a defined rule.** `rule.retired` (person, `admin` of the rule's
   scope, `data.rule` a `rule.defined`) takes it out of force for good; the
   definition stays (`retired_by`). `agatha rule retire <version>` drafts it.
   Vector: `retired_rule`.
3. **A gate follows a supersession.** A gate that lists a decision's version
   follows `superseded_by` recursively and enforces the replacement's rule; a
   replacement without rule enforces nothing in that slot
   (`gates.<id>.enforces`). Vector: `gate_follows_supersession`.
4. **Replacing a gate.** Optional `gate.configured.replaces` (a gate in the
   causal history, `admin`): the replaced gate counts at no point. `agatha gate
   configure --replaces <gate>`; the web's "Replace this gate". Vector:
   `replaced_gate`.
5. **A rule's content.** The fields of each known kind (catalog `rules`) are
   checked on receipt, on `decision.proposed` and `rule.defined`: a malformed
   known kind makes the event invalid. An unknown kind stays valid, and the
   gates enforcing it report `unknown_kind` (decision 0099). Vectors:
   `structural.json`.

SPEC sections 6, 8, 9, 11 and appendix A, the catalog (`rule.retired`,
`rules`, `rule.op`), the reference implementation and the vectors changed in
the same PR; implemented in core, the node, the CLI, the MCP tool, the Action
and the web (decisions 0097 to 0099). `PROJECTION_VERSION` is 7.
