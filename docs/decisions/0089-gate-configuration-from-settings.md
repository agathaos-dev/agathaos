# 0089. Configuring gates from Settings, with drafts shared with the CLI

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session `sha256:bf587a40…` on task "Web: rules in force, gate
  configuration, violations and disputes"
  (`sha256:416e08d421be25d71ca35a2a090cf85938b56d497e86ac0548d36b0643eb96cf`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR.
  It extends decisions 0054 and 0066 (person drafts from the web, signed on the
  Sign page) and changes no event format, State document or projection, so no
  Agatha decision was proposed.

## Context

Spec 06 lists gates under Settings. `gate.configured` is a person event that
needs `admin` (catalog). Its data:

- `point`: `merge`, `close` or `deploy`;
- `rules`: rule versions in its causal history;
- `strict`;
- `evaluators` (optional): key ids.

A strict gate accepts only evaluations signed by its evaluators, and the
evaluators of any gate close its disputes (SPEC sections 8 and 9). A system
event needs a key registered with that node (`key_not_owned`), so only node
keys registered for a node can sign an evaluation.

Every `gate.configured` creates a new gate, and nothing replaces or retires
one (spec question 0018, item 4).

Person events are signed only with a passkey (docs/ARCHITECTURE.md, invariant 4). Phase 5 adds `agatha gate configure`, which builds the same data.

## Decision

- **Read.** `GET /api/t/{team}/gates` is task 5's `gates.view_all` (decision
  0087): each gate with its rules, evaluators, results and disputes. For
  Settings it adds, beside those fields:
  - who configured each gate and when, with the gates in configuration order;
  - `rules` (the versions in force, oldest first) and `rule_docs` (each
    version named, with its decision's subject and state);
  - `evaluators` (active node keys registered for a node) and `keys` (who
    holds each key);
  - `points` (the catalog's), `targets`, the person's unsigned
    `gate.configured` drafts, and `actions`.

  `actions` comes from core's new `agatha_core.rules.gate_actions`: an admin of
  the team with a passkey that signs.
- **Draft.** `POST /api/t/{team}/drafts` accepts `gate.configured`, checked by
  `gates.check_configure`, shared with `agatha gate configure` (decision
  0087). It refuses:
  - data core's model rejects, or a strict gate without evaluators (422);
  - a person core does not allow (403);
  - a rule version out of force for good (409). A rule in force is accepted,
    and so is one that may come into force: a proposed decision, or an
    unsigned `rule.defined` or proposal with a rule on this node. Drafts are
    signed in the order they were made, so the rule and the gate can be
    signed in one batch;
  - an evaluator that is neither an active node key of a node nor in an
    unsigned registration of one (409);
  - an identical waiting draft (409).

  `gates.configure_data(point, versions, strict, evaluators)` builds the data:
  versions in order, each once; evaluators sorted, each once, and left out
  when there are none. The Sign page shows each listed version by its decision
  or rule, and each evaluator with its node and person.
- **Web.** Settings → Gates lists the gates. Its form picks:
  - the point;
  - rule versions among the rules in force;
  - `strict`;
  - evaluators among the node keys.

  A strict gate without evaluators cannot be submitted: it would accept
  nothing. "Configure a
  new gate from this one" fills the form from a gate and leaves out, by name,
  the rules no longer in force. The page says that each configuration is a new
  gate and that the earlier one keeps counting.

## Alternatives considered

- **Rules in force only.** The first version of this PR refused proposed
  decisions and unsigned rules. Task 5's CLI accepts them so that a person signs
  the rule and the gate in one batch; the shared check follows it. A rule out
  of force for good (a superseded, rejected or conflicted decision) is still
  refused: listing it would enforce nothing. The Settings form offers the
  rules in force (spec question 0025, item 2).
- **Any rule version.** SPEC accepts any rule version in the gate's history.
- **Any key id as an evaluator.** SPEC does not check `evaluators`. A key that
  is not a registered node key of a node never signs an evaluation, so a
  strict gate listing it would accept nothing from it.
- **Replacing a gate in place.** Only possible with a spec change
  (`gate.configured.replaces`, spec question 0018, item 4). The spec is not
  changed here.
- **A separate draft route for Settings gates.** The one draft route already
  dispatches by type to the inbox, member and now gate checks.
- **A module of its own for the web's reads.** Task 5's PR #35 already had
  `agatha_node.gates` and `GET /api/t/{team}/gates`; this builds on them.

## Consequences

- An admin configures gates in the browser, signed with a passkey; no agent
  route drafts `gate.configured` (invariant 5 is unchanged: `POST /agent/events`
  refuses person types).
- Until spec question 0018 item 4 is settled, every reconfiguration adds a
  gate, and every `close` gate must pass for a task to be done.
