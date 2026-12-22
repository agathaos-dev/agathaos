# 0025. Rules and gates in the web: reconfiguring, which rules and keys a gate may list, what a view shows

- Status: Resolved
- Found in: phase 5, rules and gates in the web (decisions 0088 and 0089)
- Pinned by:
  - `node/tests/test_gates_api.py` (the gates view, drafts and refusals);
  - `node/tests/test_gate_views.py` (Decision, Task and inbox views);
  - `web/src/*.test.tsx` and `web/src/web.test.ts` (display);
  - `node/tests/test_e2e_gates.py` (Chromium).

The web lets an admin configure gates and shows each gate's evaluations,
violations and disputes. SPEC sections 8 and 9 do not settle some of what it
needs. The points below are readings the web makes today.

## Ambiguities and the reading implemented

1. **Reconfiguring a gate.** Each `gate.configured` is a new gate (spec
   question 0018, item 4).
   - Implemented: "Configure a new gate from this one" drafts another gate, and
     the page says that the earlier one keeps counting. A task needs every
     `close` gate to pass, so a stale gate can block it for good.
   - Proposal: 0018 item 4 (`gate.configured.replaces`); the web would then
     offer "replace" instead.
2. **Which rule versions a gate may list.** SPEC needs only a rule version in
   the gate's causal history. A proposed decision's rule would be enforced once
   the decision is signed.
   - Implemented: the node accepts a version in force or one that may come
     into force (a proposed decision, an unsigned rule draft), as `agatha gate
     configure` does, and refuses one out of force for good (409). The
     Settings form offers only the rules in force.
   - Proposal: SPEC or spec 05 says which versions a gate may list; the form
     could offer proposed decisions, marked "enforced once signed".
3. **Which keys may be evaluators.** SPEC does not check
   `gate.configured.evaluators`: any string is accepted.
   - Implemented: the node offers active node keys registered for a node, the
     only keys that can sign a system event, and also accepts one in an
     unsigned registration. A strict gate needs one (422).
   - A gate whose evaluators are all revoked keeps its disputes open for good;
     the views mark a revoked evaluator as such.
   - Proposal: SPEC section 9, `evaluators` must name node keys registered in
     the gate's causal history (`reference_unknown`).
4. **"Recent evaluations" in the Decision view.** It shows the gate's last 10
   evaluations, whatever their `rule_versions`. That can include one made
   before the decision was signed, which did not enforce its rule.
   - The form of `rule_versions` is not settled (0019, item 4), so the node
     does not filter on it.
   - Proposal: once it is a list of event ids, show only the evaluations that
     enforced this version.
5. **Links to code.** Only `file` anchors on `github.com` link, to the
   commit's permanent URL with `#L<line>`. Other hosts are shown as text.
   - Proposal: a link template per host in the node's config, or anchors that
     carry a URL.
6. **Violations of other rules.** On a decision's page, an evaluation shows
   only the violations naming that decision's version, and counts the others.
   A violation without `rule` is counted as another rule's.
   - Proposal: SPEC requires `rule` in every violation (0019, item 5).

## Proposed SPEC wording

- Section 9, "Strict gates" (item 3): "Every entry of
  `gate.configured.evaluators` names a node key registered with a `node` in the
  event's causal history (`reference_unknown`)."
- Item 1: see 0018, item 4.

## Proposed vectors

- Item 3: a gate listing an unregistered key, invalid by authority.

## Resolution

Answered by the maintainer on 2026-10-24. Items 1 to 3 are applied in PR #41,
"Spec answers 1: rules and gate configuration" (decision 0098):

1. **Reconfiguring a gate.** Settled by 0018, item 4:
   `gate.configured.replaces`. The web's "Configure a new gate from this one"
   is now "Replace this gate", and a replaced gate shows as replaced.
2. **Which rule versions a gate may list.** SPEC stays permissive (a version in
   the causal history). Spec 05 ("Gates") states the node's policy: a version in
   force, or one that may come into force (a proposed decision, an unsigned rule
   draft); one out of force for good is refused. The Settings form keeps
   offering the rules in force only.
3. **Which keys may be evaluators.** SPEC section 9: every entry of
   `gate.configured.evaluators` names a node key registered with a `node` in the
   event's causal history (`reference_unknown`). Vector:
   `strict_gate_evaluators`.

Items 4 and 6 answered by the maintainer on 2026-10-24 and applied in PR #42,
"Spec answers 2: gate evaluations and disputes":

4. **Recent evaluations** on a decision's page are those whose `rule_versions`
   include its version (decision 0102).
6. **Violations of other rules.** Every violation names its rule in `rule`
   (decision 0100), so the count is exact.

Item 5 (links to code on hosts other than GitHub) is deferred: a link template
per host, when a team on another host appears.
