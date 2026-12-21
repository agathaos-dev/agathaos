# Spec 01 — core

Package `agatha_core`. Pure Python, no network, no clock in projection.
Starts from `spec/reference/agatha_ref.py`, which it replaces as the production
implementation; the reference stays as the vector generator.

## Modules

| Module | Responsibility |
| --- | --- |
| `canonical` | RFC 8785 subset, NFC and integer checks (port of the reference) |
| `ids` | id computation, signed message, batch message and challenge (`webauthn-es256-batch`), batch bounds |
| `crypto` | ed25519 sign/verify; webauthn-es256 and webauthn-es256-batch verify (assertion parsing, challenge, origin, UP/UV flags) |
| `content` | Separable content formats (spec sections 3, 10): AES-256-GCM blobs, HPKE-wrapped scope keys, signed wrap records; never used by the projection |
| `catalog` | Loads `spec/schemas/catalog.json`; typed accessors |
| `models` | Pydantic models for the envelope and every `data` payload |
| `validate` | Structural check (spec section 8), returns `valid`, `pending` or `invalid` with a stable reason code |
| `order` | Topological order with (ms, c, id) tie-break; incremental insertion |
| `store` | `EventStore` protocol; `LogStore` with SQLite and Postgres backends (append-only, decision 0140) |
| `projection` | Builds state from ordered events; authority checks; conflicts |
| `sqldb` | Node-local tables and the projection tables on SQLite or Postgres (decision 0140) |
| `metrics` | Dogfood metrics per day from the valid events and the State they project to; read-only (decision 0057) |
| `task_view` | What the Task view shows about a task, read from the State and the canonical log: basis of its state, timeline events, decisions in scope, gate results, actions; read-only (decision 0060) |
| `rules` | Rules a gate enforces (versions in force), evaluation of the evidence rules `requires_evidence` and `threshold` on a target, open gate disputes no signal names; read-only over the State (decision 0070) |
| `report` | Change-management report from projection (phase 6) |

## Store

SQLite table, as built (phase 1):

```
events(seq INTEGER PRIMARY KEY AUTOINCREMENT,   -- arrival order
       digest TEXT NOT NULL UNIQUE,             -- sha256 of the stored bytes: duplicates
       id TEXT, body BLOB NOT NULL, type TEXT, received_at INTEGER NOT NULL,
       status TEXT CHECK(status IN ('valid','pending','invalid')),
       reason TEXT NOT NULL, detail TEXT NOT NULL)  -- stable code and message
-- unique index on id where status = 'valid'; triggers abort DELETE, any change of
-- seq/digest/id/body/type/received_at, and any status change except pending -> valid/invalid
-- and invalid -> valid/pending (a new check, decision 0204)
```

Rows are keyed by arrival, not by id, so a forged copy of an event (same id,
other signature) cannot block the real one. A second valid signature of an
accepted event is stored as invalid `duplicate_id`. Keys and team origins for
the structural check come from the event's causal history; an event whose
parents are missing is pending before any key check (spec section 8).

A verdict comes from the rules of the node that stored the row. `recheck_invalid`
checks every invalid row again with the node's current rules (decision 0204): a
row they accept turns valid, or pending while a parent is not valid, and the
pending rows it unblocks resolve. A row still rejected keeps its first reason,
and a `duplicate_id` stays. `agatha serve` runs it on each team's first round,
and `agatha verify --repair` before its checks.

Postgres, as built (task C3, decision 0140): `PostgresEventStore` keeps the
same table in one schema per team (`seq` an identity column, `body` BYTEA)
with the same index, and a trigger that refuses DELETE, TRUNCATE and the same
changes as the SQLite triggers. `LogStore` holds the rules above once; the two
backends only run its SQL. A node uses Postgres when `AGATHA_DATABASE_URL` is
set; its own tables (projection cache, log-file marks, ingestion cursors) then
go to the same schema through `sqldb.Database`, which also holds the
projection tables' read and write.

Projection tables are owned by `projection` and can be dropped and rebuilt.

## Projection

Input: all `valid` events in canonical order. Output: a `State` object, persisted
to projection tables, plus a list of `invalid_by_authority` events and `conflicts`.

### Authority check

For each event, evaluate against the state as of its causal history (events
reachable through `parents`), not the global state:

- signing key registered and not revoked in that history;
- signer holds a role listed in `catalog.types[type].roles` in that history, with
  scope covering the target entity (`team` scope covers everything);
- relational roles: `owner` (key owner), `queue_owner` (the queue's person);
- references resolve to entities of the expected type.

Implementation note: keep, per event, the set of ancestor ids lazily via the
ordered list, or maintain role/key timelines and check "granted before and not
revoked before" using ancestry queries. Correctness first; optimize with tests.

### Entities and computed states

**Task** (`task.created`):

| State | Condition |
| --- | --- |
| `open` | Created, no session started |
| `blocked` | Has a confirmed dependency on a task that is not `done` |
| `in_progress` | At least one `session.started` and no PR that counts |
| `in_review` | At least one PR that counts, and not `done` |
| `done` | All PRs that count for the task are merged, and the task's `close` gate passed (or no close gate is configured) |
| `deployed` | `done`, and for every repo involved a `deployment` delivery includes the merge commits |
| `cancelled` | `task.cancelled` |

A PR references a task when its delivery event carries `task`, or when a commit
in it carries the `Agatha-Session` trailer of a session on that task (any of the
commit delivery's `session` and `sessions`). A PR closed without merge
(`pr_closed`) does not count. Evidence anchored to a commit is listed under the
tasks of the PRs that count and contain it. The normative list is spec appendix A.

**Initiative**: state derived from its tasks (all done → done; any in progress → in progress).

**Decision**: `proposed` → `signed` | `rejected`; `signed` → `superseded` once the
new decision a `decision.superseded` names (`by`) is signed. Two concurrent
transitions → `conflicted`. The document lists the valid transitions in `history` and, in
`supersedes`, each supersession with the transitions it directly follows (the
latest ones in its causal history: one in a chain, several when it resolves
concurrent transitions).

**Queue**: per person, the last `queue.confirmed` in order; concurrent
confirmations for the same person → conflict. A confirmation lists exactly its
proposal's tasks (`invalid_queue`). `queue_orders.<person>` is the order of the
algorithm `queue/1` at that point (`agatha_core.queues`, SPEC appendix A,
"Queues"); a proposal's `basis` gives it again (`queues.recompute`). A queue
proposal is `proposed`, `dismissed` or `confirmed`, and `replaced_by` the first
later proposal of its person that saw it (decision 0116).

**Proposals**: `proposal.dismissed` closes a task, dependency or queue
proposal; a later acceptance or confirmation still holds. What a person may
sign on one is `agatha_core.proposals.proposal_actions` (decision 0118). A
`dependency.confirmed` or `proposal.dismissed` with `proposals` (SPEC section 6,
"Lists of proposals") acts on each of them, all or none: the projection checks
every id in the order listed before it changes any (`models.listed_proposals`);
what a person may sign on every proposal of a list is
`proposals.list_actions` (decision e0e7a851, record 0199).

**Signal**: `raised` → `handled`.

**Gate result** per target (PR or task): latest accepted `gate.evaluated` per gate;
if the gate is `strict`, only evaluations signed by trusted evaluator nodes count.
`disputed` while a dispute of the gate and target is open (decision 0072).

**Rule** (`rule.defined`, or a `decision.proposed` that carries `rule`): its
version is the id of that event; in force from a definition, and while its
decision is `signed` (decision 0069).

### Conflicts

Computed, never stored as events: concurrent `queue.confirmed` for one person;
concurrent `decision.signed`/`decision.superseded` on one decision; `role.revoked`
concurrent with an event that used the role; disputed gate evaluations (two
evaluations of the same inputs with different results). Each conflict appears in
the inbox of admins/deciders of its scope.

### State document

`project(events, until=None)` returns a `State` whose `to_json()` is canonical
JSON (byte-identical for the same event set). Top-level keys: `team` (or
`organization` in an organization log), `projects`, `replicas`, `persons`,
`keys`, `roles`, `initiatives`, `tasks`, `task_proposals`, `dependencies`,
`queue_proposals`, `queues`, `queue_orders`, `sessions`, `evidence`, `decisions`, `signals`,
`prs`, `rules`, `gates`, `gate_results`, `trace_levels`, `suppressed_scopes`,
`conflicts` (`{kind, subject, events, resolved_by?}`, and for `gate_disputed`
also `target` and `signals`), `inbox` (see below),
`invalid_by_authority` (`{event, reason}`), `events` (count), `at` (last event
id) and `projection_version` (an integer bumped whenever the document changes
shape; the node rebuilds a stored projection of another version). Conflict kinds:
`queue_concurrent`, `decision_concurrent`, `role_revoked_concurrently`,
`gate_disputed`. Authority reasons: `team_exists`, `no_team`, `wrong_team`,
`key_unregistered`, `key_revoked`, `key_not_owned`, `bad_signature`,
`role_missing`, `reference_unknown`, `person_exists`, `key_exists`,
`already_revoked`, `initiative_cancelled`, `invalid_changes`,
`already_cancelled`, `invalid_dependency`, `invalid_transition`,
`not_session_owner`, `invalid_ref`, `decision_closed`, `decision_not_signed`,
`invalid_choice`, `untrusted_evaluator`, `already_handled`, `already_retired`,
`not_tracked`, `invalid_queue`, `origin_exists`, `origin_unregistered`,
`rp_id_exists`, `rp_id_unregistered`,
`wrong_log`, `project_exists`, `repo_exists`, `organization_exists`.
Decisions, task proposals and ended sessions show their separable content as
`content: {hash, key_scope, suppressed}`; a session's comes from its
`session.ended` (decision 0047). Tasks and initiatives show their brief as
`brief: {event, hash, key_scope, suppressed}` (decision 0107).

### Payload conventions

Optional fields the projection reads (the catalog allows extra fields):
`key.registered.node` (node of a system key), `gate.configured.evaluators`
(trusted evaluator key ids for strict gates, and the evaluators that resolve
disputes), `delivery.observed.task`, `.session`, `.sessions`, `.merge_commit`,
`evidence.recorded.task`, `.session`, `.repo` and `.workflow` (the groups of
`requires_evidence`), `.source`, `.counts`, `.new`, `.new_counts` (analysis
evidence), `decision.proposed.rule`, `signal.raised.scope`, `.evaluations` (the
gate evaluations a dispute's signal names), `task.created.proposal` (the task
proposal it accepts), `implements` on `task.proposed` and `task.created` (the
decisions the task applies), `task.proposed.anchors` and `task.updated.anchors`
(their `tracker` anchors), and `line` on `file` and `symbol` anchors (typed, not
read). `evidence.recorded.ref` is typed but not read (ingestion dedupes on
`repo` and `ref`). PR deliveries use the PR number as `ref`; commit anchors link commits,
PRs, deployments and evidence. Authority rules are spec section 9; these
conventions are spec appendix A (spec questions 0001 to 0005, resolved on
2026-10-22).

### Inbox

`inbox` lists the open items of `docs/specs/04-decisions-inbox.md` ("Inbox"),
ordered by severity (descending), then age (canonical position of the event
that opened the item, oldest first). Each item:
`{kind, subject, scope, severity, opened_by, ms, to, anchors, evidence}`, where
`kind` is `signal`, `conflict`, `decision`, `queue_proposal`,
`dependency_proposal`, `dependency_proposals`, `task_proposal` or
`rule_violation`; `subject` is the
entity id (for a conflict, the conflict's subject; for a rule violation, the
gate evaluation); `to` the sorted person ids who see it; `evidence` the ids of
evidence whose `refs` name the item and, for a rule violation, its target's
evidence (on a PR target's commits, or the task target's `evidence`). Conflict
items add `conflict` (its kind) and `events`, and a gate dispute its `target`
key; rule violations add `gate`, `target`, `result`, `violations` and `rules`
(the known rule versions its violations name). A rule violation has the scope
of the rules it violates (`team` when they have several scopes, or none) and
goes to the deciders of each of their scopes (decision 0073). A rule violation
on a PR closed without merge is not open; a `disputed` result shows as its
`gate_disputed` conflict only.
Task proposals carry `state` (`proposed`, `accepted`, `dismissed`) and, once
accepted, `task`. A queue proposal item adds `person`; it is open while its
proposal is `proposed`, not replaced, unseen by a confirmation of the person's
queue and lists a task (decision 0116). The open dependency proposals of one
initiative (of their `from` task) and one proposer fold into one
`dependency_proposals` item: its `subject` and age are the first's, it adds
`proposals` (their ids, in canonical order) and `proposed_by` (the actor's
`kind` and `person` and `tool`, or `node` and `source`), and has no anchors; a
proposal alone in its group stays a `dependency_proposal` item (decision
e0e7a851). Decision 0038; readings: spec question 0007, Agatha decision
`sha256:d6d1cea9…`.

### Time travel

`project(events, until=event_id)` returns the state using only events up to that
point in canonical order. Used by `agatha state --at`.

## Tests

- All `spec/vectors` pass through `agatha_core` (not only the reference).
- New projection vectors in `spec/vectors/projection/` (phase 1): multi-repo task
  closure; superseded decision; concurrent queues; role revoked concurrently;
  key revoked then old event; suppression keeps state. Added with the spec
  resolutions of 2026-10-22: team authority, key ownership, node key
  registration, strict gate evaluators, PR closed without merge, squash commit
  of two tasks, CI evidence under PR tasks.
- Property test: projecting any permutation of the same event set gives the same state.
- Rebuild test: drop projection tables, rebuild, compare byte-identical JSON of state.

## As built (spec resolutions, 2026-10-22)

Spec questions 0001 to 0005 are resolved (decision 0040); spec sections 3, 8
and 9 and appendix A now state what core implemented, with these changes:

- `task.created` allows only person actors: a system `task.created` is
  structurally invalid (`actor_kind_not_allowed`), no longer invalid by
  authority (`role_missing`).
- `delivery.kind` adds `pr_closed`. The projection keeps a PR's state (`open`,
  `merged`, `closed`); a merge wins over a close in any order; closed PRs are
  left out of `tasks.<id>.prs` and of the task state.
- `delivery.observed.sessions` (list of session ids) is typed and every entry
  is a reference (`reference_unknown`); each session's task is linked by the
  commit, like `session`.
- `tasks.<id>.evidence` lists, in canonical order, the evidence with `task` or
  `session` on the task and the evidence with a commit anchor contained in a PR
  of the task. `evidence.<id>.task` stays the direct link only.
- `evidence.recorded.repo` and `.ref` are typed (`repo` in section 7 form,
  `ref` an integer or non-empty text).
- Inbox (after decision 0038): a rule violation on a PR closed without merge
  leaves the inbox; a rule violation shows its target's evidence, so CI
  evidence reaches it through PR commits and `sessions`.
- `projection_version` is 2: stored projections of version 1 are rebuilt.

## As built (Decision view, decision 0058)

- `decisions.<id>.supersedes` maps each `decision.superseded` in the
  decision's `history` to the ids of the transitions it directly follows;
  `{}` without supersessions. `projection_version` is 3.
- `decision_actions(doc, decision_id, person)` reads a State document: the
  person event types `person` may sign on the decision at the end of the log,
  `decision.signed` and `decision.rejected` for a proposed one and
  `decision.superseded` for one signed or superseded, when `person` holds
  `decider` in the team or the decision's initiative (`holders`, which the
  inbox uses for its recipients too); none for a rejected or conflicted
  decision. The node checks drafts with it and the Decision view shows its
  actions from it.
- The chain is the transitions of one decision: `decision.superseded` names
  the decision it changes (`original`) and picks one of its alternatives.
  Readings: spec question 0011 (resolved).

## As built (Task view, decision 0060)

Module `task_view`, pure reads of a State document (and, for the timeline and
the decisions, of the valid events in canonical order); the State and
`projection_version` do not change:

- `task_basis(doc, task)`: the conditions of the task's state that hold, as
  `{code, ...}`: `cancelled` (`event`); `blocked_by` (`task`, `state`) per
  blocker; `no_session` for `open`; `no_pr` (`sessions`) for `in_progress`;
  with PRs that count, `pr_open` or `pr_merged` (`repo`, `number`) per PR, then
  `close_gate` (`gate`, `result` or null) per close gate or `no_close_gate`,
  and `deployed` last for a deployed task.
- `task_events(doc, events, task)`: ids of the events about the task, in the
  order given: its creation and the proposal it accepted; events whose `task`
  is the task or whose `session` / `sessions` name one of its sessions; its
  evidence (`tasks.<id>.evidence`); the deliveries of its PRs that count and the
  deployments that include their merge commits; dependency events of its
  dependencies; gate evaluations of the task or its PRs. Events invalid by
  authority are kept.
- `task_decisions(doc, events, task)`: decisions whose scope is the team or the
  task's initiative, not rejected, in proposal order.
- `task_gate_results(doc, task)`: `gate_results` entries for the task and its
  PRs that count (keys from `projection.target_key`, now public).
- `task_actions(doc, task, person)`: `task.cancelled` when `person` holds a
  role the catalog lists for it in the team or the task's initiative and the
  task is not `done`, `deployed` or `cancelled` (spec question 0012, item 1).
  Since decision 0121 it lists `task.updated` first, when `person` holds a role
  the catalog lists for it there, in any state (spec question 0043, item 1).
- `initiative_actions(doc, initiative, person)` (decision 0121):
  `initiative.updated` when `person` holds a role the catalog lists for it in
  the team or the initiative, unless the initiative is `cancelled`.

## As built (signals and conflicts, decision 0062)

- `signals.<id>.raised_by` is the actor of `signal.raised` (`kind` with
  `person` and `tool`, or `node` and `source`).
- Conflict items of `inbox` add `resolution`, the person event type that
  resolves the conflict when signed now: `decision.superseded` for a
  `decision_concurrent` conflict when no transition of the decision is a
  rejection, `queue.confirmed` for `queue_concurrent`; absent for
  `role_revoked_concurrently`, `gate_disputed` and a decision conflict with a
  rejection. `projection_version` is 4.
- `conflict_actions(doc, item, person)` reads a State document: the item's
  `resolution` when `person` holds a role of that type in the team or the
  item's scope, or owns the queue of a queue conflict. `decision_actions`
  offers `decision.superseded` on a conflicted decision when
  `conflict_actions` does for its conflict.
- Readings: spec question 0013, Agatha decision `sha256:24a343ab…`.

## As built (supersession chain, decision 0064)

- `decision.superseded` names the new decision that replaces the original
  (`data.by`, spec section 9); `choice` is gone from it. A supersession may
  resolve a signature concurrent with a rejection; a superseded decision is
  closed (`decision_closed`); `by` must be open (`invalid_by`).
- A decision's document: `superseded_by` is the decision that replaced it, once
  that decision is signed (state `superseded`); until then the state stays
  `signed` and `pending_by` names it while it is a proposal (a rejected one is
  not linked). `choice` is the choice of the last
  signature. `replaces` lists the decisions it replaces, in the order of their
  supersessions (`[]` when none). `projection_version` is 5.
- `decision_chain(doc, decision)`: the decisions supersessions link to it,
  oldest first. `replacement_candidates(doc, decision)`: the decisions that may
  be `by` in a supersession of it signed now (open proposals and decisions
  signed once, outside its chain). `decision_actions` offers nothing on a
  superseded decision; the inbox's `resolution` for a decision conflict is
  `decision.superseded` unless only rejections are in it.
- Readings: spec question 0014, Agatha decision `sha256:725ce2cc…`.

## As built (members and keys, decision 0066)

New pure module `agatha_core.members` (in `PURE_MODULES`), read-only over the
State; `PROJECTION_VERSION` is unchanged.

- `members(doc)`: persons in id order with `name`, `added_by`, `roles` (scope ->
  roles at the end of the log) and `keys` (presence, node, encryption; by id),
  each with `key_class`, `node`, `registered_by`, `revoked_by` and `active`.
  `presence_keys(doc, person)`: the person's registered, unrevoked passkeys.
- What a person may sign, per spec section 9, needing a passkey that signs:
  `team_actions` (`person.added`, team admin), `role_scopes` (team for a team
  admin, plus initiatives where they hold admin), `person_actions`
  (`key.registered` of a member's passkey: the member or a team admin),
  `key_actions` (`key.revoked`: the key's person or a team admin).
- Warnings before a revocation: `key_revocation_warnings` (`last_presence_key`,
  then `no_admin_left`, `no_decider_left` when nobody else holding that role in
  the team keeps a passkey) and `role_revocation_warnings` (the last two, for
  the last such signer's team role).
- Readings: spec questions 0015 and 0016, Agatha decisions
  `sha256:1d864eec…` and `sha256:694d08b2…`.

## As built (rules and gates, decisions 0069 to 0073)

Phase 5, task "Rules and gates in core". SPEC sections 6 ("Analysis evidence"),
8 ("Rules", "Gate evaluations"), 9 ("References") and appendix A ("Rules",
"Conflicts"), the catalog (`analysis.level`) and five projection vectors
changed together. `projection_version` is 6.

- `rules.<version>`: `rule`, `scope`, `origin` (`rule.defined` or
  `decision.proposed`) and `in_force`, for every defined rule and every
  decision that carries a rule; a decision's rule is in force while the
  decision is `signed`.
- `gate.configured.rules` entries are event ids, each a rule version in the
  gate's causal history (`reference_unknown`).
- `prs.<pr:repo#number>`: `repo`, `number`, `state`, `merge_commit`, `tasks`
  and `evidence` (on its commits, canonical order), closed PRs included.
- `evidence.<id>.anchors`: the anchors among its `refs`; analysis evidence
  adds `source`, `counts` and `new`.
- `gate_disputed` conflicts: one per inputs, with `target` (the target key) and
  `signals` (signals whose `evaluations` name one of its events, canonical
  order); resolved by the first evaluation of the gate and target by one of
  its `evaluators` that has every other disputed evaluation, two of them with
  different results, in its causal history. `signals.<id>.evaluations` as
  recorded; each must be a valid `gate.evaluated` in the signal's causal
  history (`reference_unknown`).
- Inbox: rule violations take the scope of their rules and add `rules`; gate
  dispute items add `target`.
- `agatha_core.rules` (pure, in `PURE_MODULES`): `rules_in_force(doc, gate)`,
  `target_evidence(doc, target)`, `evaluate_rule(doc, version, rule, target)`,
  `evaluate(doc, gate, target, scanned)` and `unsignaled_disputes(doc)`;
  semantics in spec appendix A and `docs/specs/05-scanner-rules-gates.md`.
- Readings: spec questions 0018, 0019 and 0020 (resolved).

## As built (spec answers 1: rules and gate configuration, decisions 0097 to 0099)

Spec questions 0018 (all items), 0025 (items 1 to 3) and 0026 (item 1). SPEC
sections 6, 8, 9, 11 and appendix A, the catalog (`rule.retired`, `rules`,
`rule.op`), the reference implementation and the vectors changed together.
`projection_version` is 7.

- Payloads: `agatha_core.models.rule_problem(rule)` checks a rule of a known
  kind (catalog `rules`, field types of SPEC section 8); `rule.defined`,
  `decision.proposed.rule` and each alternative's `rule` go through it, and a
  `decision.proposed` with `rule` and an alternative with `rule` is invalid
  (`data_invalid`). `rule.retired` (`rule`) and `gate.configured.replaces` are
  typed.
- `rules.<version>`: decisions with rules on alternatives are listed too; their
  `rule` is the chosen alternative's (absent while nothing is chosen, when it
  has none, or when concurrent signatures choose different rules). In force
  while `signed`, or `conflicted` between signatures that choose the same rule.
  A retired `rule.defined` has `in_force` false and `retired_by`.
- `gates.<id>`: `enforces` (sorted versions in force, a superseded decision's
  replaced by the decision at the end of its chain), `replaces`, and on a
  replaced gate `replaced_by` (canonical order). A replaced gate counts for no
  task's `done`, and its rule violations and disputes leave the inbox.
- Authority: `rule.retired` needs `admin` in the rule's scope, a `rule.defined`
  in its history and no earlier retirement there (`already_retired`);
  `gate.configured.replaces` a gate in its history; every evaluator a node key
  registered for a node in its history (`reference_unknown`).
- `agatha_core.projection`: `carries_rule`, `chosen_alternative`,
  `decision_rule` and `replaced`, pure helpers over payloads and gate docs.
- `agatha_core.rules`: `rules_in_force` reads `enforces`; `evaluate_rule`
  gives `unknown_kind` for a kind it does not know; `unsignaled_disputes`
  skips replaced gates.

## As built (spec answers 2: gate evaluations and disputes, decisions 0100 to 0102)

Agatha decision `sha256:51739b28…` (alternative 0) and spec questions 0019
(items 4 and 5), 0020, 0021, 0022 (items 1 to 3, 6 and 7), 0024, 0025 (items
4 and 6) and 0026 (item 2). SPEC sections 7, 8, 9, 11 and appendix A, the
catalog (anchor kind `task`), and the vectors changed together.
`projection_version` is 8.

- Payloads: `gate.evaluated.rule_versions` is a sorted list of event ids
  without repeats, every violation an object with `rule` (an event id), and
  `base` (a commit) and `evidence` (sorted evidence ids) are optional. Anchor
  kind `task` (`task`, an event id).
- Authority: every entry of `gate.evaluated.evidence` is an
  `evidence.recorded` in its causal history (`reference_unknown`).
- `agatha_core.projection`: `dispute_inputs(data)` (gate, target, commit,
  `base`, `rule_versions`, `evidence`; an absent field is a value of its own),
  `outcome(data)` (`result` and `violations`) and `shared_scope(rules, gate)`.
- `gate_results`: on a gate with `evaluators`, only their evaluations set it.
  `gate_disputed` conflicts group evaluations by `dispute_inputs` that do not
  share an `outcome`; resolved by the first trusted evaluation of the gate and
  target that saw two that disagree and with which every one it did not see
  agrees; in the scope of `shared_scope`. A signal whose disputes are all
  resolved leaves the inbox.
- `agatha_core.rules`: `evaluate(doc, gate, target, scanned, evidence=None)`
  returns `evidence` (what its evidence rules read) and, with `evidence`, reads
  only that; `dispute_scope(doc, gate)`; `dispute_signal(doc, dispute,
  evaluation)` (severity 2, scope, anchors, evaluations).

## As built (spec answers 3: evidence rules and SARIF, decisions 0103 to 0105)

Spec questions 0019 (items 1 to 3, 6 and 7), 0022 (items 4 and 5), 0023 and
0026 (item 3). SPEC sections 3, 6, 7, 8 and appendix A, the catalog
(`anchors_optional`, `rules_optional`), the reference implementation and the
vectors changed together. `projection_version` is 9.

- Payloads: `evidence.recorded.workflow` (a non-empty string) and `.new_counts`
  (the form of `counts`) are typed; `requires_evidence.workflow` is checked by
  `rule_problem` (catalog `rules_optional`); `threshold.metric` may be
  `new.<level>`. `models.anchor_problem(data)` checks `line` (an integer ≥ 1)
  on `file` and `symbol` anchors in `data.anchors` and `data.refs`;
  `validate` runs it in step 3.
- State: `prs.<key>.commits` (the PR's commits as `{repo, sha}`, sorted);
  `evidence.<id>` adds `repo`, `workflow` and, for an analysis, `new_counts`.
- `agatha_core.rules`: `target_prs(doc, target)` (the PR target, or a task's
  PRs that count), `pr_evidence(doc, pr, among)`; `target_evidence` of a task
  is the evidence on its PRs. `requires_evidence` reads, on each PR, the latest
  evidence of each `(repo, workflow)`, or of the rule's `workflow`;
  `threshold` the latest analysis of its source on each PR, `new.<level>` in
  `new_counts`. `missing` on a PR is anchored to the PR; a task without a PR
  that counts gives `missing` with no anchor; equal violations are given once.
- Readings: spec questions 0031 and 0032 (resolved, decision 0120).

## As built (batch signatures, decision 0106)

Phase 6 T1. SPEC sections 3, 4, 8 and 11, both catalogs (`actor_kinds.person.schemes`),
the reference implementation and the vectors changed together. `projection_version`
is 10; the State keeps its shape.

- `ids`: `BATCH_MIN` (2), `BATCH_MAX` (32), `batch_message(batch)` (M_B =
  `"agatha/v0:batch:" + ",".join(batch)`), `batch_challenge(batch)` (SHA-256 of
  M_B) and `batch_problem(batch, event_id)`.
- `crypto`: `WEBAUTHN_ES256_BATCH`, `WEBAUTHN_SCHEMES`; `verify_webauthn_es256`
  checks the challenge of the event's scheme (M or M_B), every other check
  unchanged; called with a malformed batch, it returns `webauthn_malformed`.
- `models`: `Signature.scheme` accepts `webauthn-es256-batch`, `Signature.batch`
  is a list of event ids; `Envelope` requires `batch` exactly with the batch
  scheme, well formed and holding the event's id (`envelope_invalid`).
- `validate`: `batch_excluded(event)` reads the catalog's `batch` of the type
  (`false`: genesis, `team.origin_added`, `team.organization_set`; `"replicas"`:
  `person.added`, `key.*`, `role.*` without `replicates`, decision 840c1d0e)
  and gives `scheme_not_allowed`, with the scheme check, so before parents are
  known; step 4 verifies both WebAuthn schemes.
- `projection`: a key id registered twice verifies batch signatures with the
  earlier key, like single ones.
- Vectors: `spec/vectors/webauthn_batch.json` (each event checked alone) and
  `spec/vectors/projection/batch_signature.json` (a chained batch with the ids
  and State of single signatures; a batch published in part).
- Reference: `agatha_ref.batch_message`, `batch_problem`, `batch_excluded`;
  `SoftAuthenticator.batch_signature_for`; `LogBuilder.emit_batch` (a context
  manager: person events emitted inside are signed by one assertion when it
  ends; `withhold` keeps the last ones out of the log).
- Readings: spec questions 0033 and 0034, Agatha decisions
  `sha256:e2c99159…` and `sha256:ff3808c4…`.

## As built (task briefs and decision links, decision 0107)

Phase 6 T3. SPEC sections 3, 6, 8, 9, 11 and appendix A ("Tasks"), both catalogs
(`task.proposed` actors, `task.updated`), the reference implementation and the
vectors changed together. `projection_version` is 11.

- Separable content kinds `task.brief`, `initiative.brief` and
  `decision.rationale` (`text`, Markdown). The projection never decrypts: it
  shows which event carries a brief, and readers ignore a kind that does not
  match its event.
- Catalog: `task.proposed` allows `agent` and `system` actors; `task.updated`
  (`task`, `changes`; actors `person` and `system`; roles `dev`, `decider`).
- Payloads: `models.implements_problem` (a sorted list of event ids without
  repeats) types `implements` on `task.proposed` and `task.created`;
  `models.changes_problem` types `task.updated.changes`, a closed object with
  optional `title` and `implements` (`models.TASK_CHANGES`). `task.proposed` and
  `task.updated` may carry `anchors`. Problems are `data_invalid`, with the
  reference implementation's messages.
- Authority: every `implements` entry is a `decision.proposed` in the event's
  causal history, whatever its scope (`reference_unknown`). A person's
  `task.updated` needs `dev` or `decider` covering the task's initiative. A
  system's `task.proposed` needs a `tracker` anchor, and its `task.updated` one
  naming the same item (`system`, `type`, `id`: `projection.tracker_item`) as
  the proposal the task accepted (`not_tracked`); a system never changes
  `implements` (`role_missing`). A system proposal records `proposed_by`
  `{node, source}`.
- State: `tasks.<id>.implements`, `.tracker` and `.brief` (the task's
  `content` is gone: the brief replaces it); `title` follows `task.updated`;
  `task_proposals.<id>.implements`, `.tracker` and `.content`;
  `initiatives.<id>.brief`; `decisions.<id>.implemented_by` (always present)
  and `.implementation` (`pending`, `in_progress`, `done`; absent without tasks
  not cancelled), computed after the task states. Spec appendix A, "Tasks".
- `agatha_core.projection`: `tracker_anchors(data)` and `tracker_item(anchor)`.
- Vectors: structural cases for connector proposals and task updates;
  `projection/task_implements.json`, `projection/tracker_task_updates.json` and
  `projection/task_briefs.json`.
- Readings: spec questions 0036 and 0037, Agatha decisions
  `sha256:294fefd8…` and `sha256:1cc5e7f6…`.

## As built (organizations and projects, phase 9, decision record 0143)

SPEC sections 1 to 6, 8, 9, 11 and appendix A, both catalogs, the reference
implementation and the vectors changed together. `projection_version` is 14.

- Catalog: types `organization.created`, `project.created`,
  `project.repo_added`, `project.repo_removed`, `project.archived`,
  `team.organization_set`, `repo.linked`, `repo.unlinked`; a type's `logs`
  (`team` when absent; access types `["team", "organization"]`); top-level
  `logs` and `organization_pattern`. `agatha_core.catalog`: `TypeSpec.logs`,
  `Catalog.is_organization_id`.
- `models`: payloads of the new types; `replicates` on the five access types;
  `team.created` takes optional `organization` and `project_event`; scope
  `organization`. `organization_problem`, `repos_problem`,
  `replicates_problem` give the reference's messages.
- `validate`: `GENESIS` (`team.created`, `organization.created`); an
  `organization.created` whose `team` is not an organization id is
  `envelope_invalid`; `batch_excluded` adds `organization.created` and
  `team.organization_set`.
- `projection`: the log's kind comes from its first event; `log_scope` is
  `team` or `organization`, used wherever "the team" scope was; `wrong_log`
  for a type outside its log or a replica in an organization log; projects,
  linked repos and replicas as in SPEC appendix A.
- Vectors: structural cases; `projection/organization_log.json`,
  `project_replicas.json`, `project_revocation_replicated.json`,
  `team_organization_set.json`.
- Tests: `core/tests/test_organizations.py` (an existing log plus
  `team.organization_set` projects the same state with `organization`; with
  `AGATHA_MIGRATION_LOG` set, the same on a live log); the invariant-5 tests
  in `node/tests/test_emit.py` and `node/tests/test_mcp.py` name the new types.

## As built (returns to a decision, decision record 0196)

- Format: `decision.proposed` MAY carry `returns_to`, an event id (SPEC
  section 6, "Returns"); `models.DecisionProposed.returns_to` gives the
  reference's message (`returns_to: must be an event id`). The catalog is
  unchanged: it lists required `data` fields only.
- Authority: `returns_to` names a `decision.proposed` with a `decision.signed`
  of it in the event's causal history (`reference_unknown` otherwise).
- State (`PROJECTION_VERSION` 17): `decisions.<id>.returns_to` on a return;
  `decisions.<id>.reverted_by` (always present): the returns, in proposal
  order, whose implementation is `done` and whose `commit` anchors name the
  `merge_commit` of a merged PR of a task, not cancelled, implementing the
  decision. Spec appendix A, "Decisions".
- `decision_graph`: nodes carry `returns_to` (null when none) and
  `reverted_by`; edges `returns_to` and `reverts` after `supersedes` and
  `shares_task`.
- Vectors: structural `decision_returning_to_a_decision` and
  `decision_returning_to_a_malformed_id`; `projection/decision_returns.json`.
