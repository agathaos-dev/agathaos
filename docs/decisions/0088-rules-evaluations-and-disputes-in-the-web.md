# 0088. Rules, gate evaluations, violations and disputes in the web's views

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session `sha256:bf587a40…` on task "Web: rules in force, gate
  configuration, violations and disputes"
  (`sha256:416e08d421be25d71ca35a2a090cf85938b56d497e86ac0548d36b0643eb96cf`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR.
  It extends decisions 0058, 0060 and 0062 (core reads, node views, the web
  computes nothing) and changes no event format, State document or projection,
  so no Agatha decision was proposed.

## Context

Spec 06 says the Decision view shows "rule and its gate results" and the Task
view "gate results". Phase 5 made a decision's rule a rule version (the
proposal's id) in force while the decision is signed, and a gate dispute a
`gate_disputed` conflict that a later evaluation by one of the gate's
`evaluators` resolves (decisions 0069 and 0072). Task 3 gave structural violations
their form: `{rule, kind, reason: "reference", from, to, references, anchors}`,
with a `file` anchor carrying `line` (decision 0080).

Before this, the Decision view listed only the latest result per target, the
inbox printed violations as JSON, and a dispute said that phase 5 would
resolve it. A person could not see which rule an evaluation broke, where in
the code, who signed the evaluation, or what would close a dispute.

## Decision

Everything below is read by the node from the State and the store; the browser
only formats it.

- **Core.** `agatha_core.rules.gate_evaluations(doc, events, gate)` lists a
  gate's evaluations in canonical order, those invalid by authority included
  (readers flag them), like `task_events`.
- **Decision view.** `rule_version` is core's `rules` entry for the decision
  (with its subject and state), so the view shows the version and whether it
  is in force. Each gate that lists the decision adds:
  - its last 10 evaluations, latest first, each with its inputs, result, the
    key that signed it and whether the gate lists that key (`trusted`);
  - only the violations naming this decision's rule, and how many others there
    are (`other_violations`);
  - its disputes: each evaluation in the conflict and the one that resolved
    it.

  `keys` says who holds each key named (person, node, active); `targets` gives
  the titles of task targets.
- **Task view.** `evaluations` holds the evaluation behind each gate result,
  `disputes` the disputes on the task and its PRs, and `keys` the key holders.
  The timeline shows each evaluation's violations.
- **Inbox.**
  - A `gate_disputed` item adds the gate (`gate_doc`), `trusted` on each of
    its evaluations, and `keys`.
  - A `rule_violation` item adds the rule versions it names (`rule_docs`).
  - Both add the title of a task target.
  - The card lists violations with their anchors, and says what closes a
    dispute: a later evaluation of the same gate and target, signed by one of
    the gate's trusted evaluators after the disputed ones. When the gate lists
    none, nothing closes it.
- **Anchors.** A `file` anchor whose `repo` is `github.com/<owner>/<name>`
  links to `https://github.com/<owner>/<name>/blob/<commit>/<path>#L<line>`.
  This is GitHub's permanent link to a file at a commit, with `#L<n>` for a
  line (docs.github.com, "Getting permanent links to files" and "Creating a
  permanent link to a code snippet", read 2026-10-24). Links open in a new tab
  without a referrer. Anchors on other hosts, and symbol anchors, are shown as
  text.

## Alternatives considered

- **Only the latest evaluation per target (`gate_results`).** Smaller, but it
  hides a forged evaluation that a strict gate refused, and the history of a
  target that failed and then passed.
- **Every evaluation of the gate.** The answer would grow with every PR; ten
  is enough to see what happened recently, and the Task view shows a target's
  own.
- **Every violation of an evaluation in the Decision view.** It would mix the
  violations of the gate's other rules into this decision's page. They are
  counted instead.
- **Code links built by the node from each repository's remote.** The node
  knows remotes only for repositories linked on this computer. The anchor's
  `repo` already names the host.
- **Filtering evaluations by `rule_versions`.** Its form is not settled yet
  (spec question 0019, item 4); the vectors use both `{}` and `[]`.

## Consequences

- `GET /api/t/{team}/decisions/{id}`, `.../tasks/{id}` and `.../inbox/{person}`
  answer more fields; existing fields are unchanged.
- Readings left open are in `docs/spec-questions/0025-rules-and-gates-in-the-web.md`.
