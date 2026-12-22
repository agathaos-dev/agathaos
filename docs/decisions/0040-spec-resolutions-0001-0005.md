# 0040. Spec update from the resolutions of spec questions 0001 to 0005

- Status: Accepted
- Date: 2026-10-22
- Source: the maintainer resolved spec questions 0001 to 0005 on 2026-10-22 and
  approved the spec change; written by the Agatha session on task "Spec: adopt
  the resolutions of questions 0001-0005", for review in its PR

## Context

Spec questions 0001 to 0005 recorded readings that core and node implemented
while `spec/SPEC.md` was silent or ambiguous: byte encodings, the WebAuthn RP ID,
which history the structural check sees, the projection's authority rules, and
ingestion gaps (closed PRs, squash commits with several trailers, CI evidence
without a task). The maintainer resolved them: adopt 0001, 0003 and 0005 as proposed;
0002 with the exact host as RP ID and no `webauthn_rp_id` field; 0004 with
`system` removed from `task.created` and the rest adopted. docs/ARCHITECTURE.md, invariant 6
requires SPEC.md, the catalog and the vectors to change together.

## Decision

- **SPEC.md.** Section 3 gains the encodings (0001), the RP ID, cross-origin and
  counter rules (0002), and unique keys without lone surrogates (0003). Section 8
  lists the stricter step 3 checks and takes keys and origins from the causal
  history, with missing parents making an event pending before the key check
  (0003). A new section 9, "Authority", holds items 1 to 7 and 10 of 0004;
  Storage and Conformance vectors become sections 10 and 11. Appendix A,
  "Projection conventions", holds items 8, 9 and 11 of 0004 and the conventions
  of 0005. Section 1 says the appendix is outside the format.
- **Catalog.** `task.created` allows only `person`; `delivery.kind` adds
  `pr_closed`. Core's packaged copy stays byte-identical.
- **Vectors.** Structural: `system_cannot_create_task`, `parents_not_sorted`,
  `unknown_key`, `missing_parent_unknown_key_pending`,
  `key_registered_concurrently` and its control `key_registered_in_history`.
  Projection: `team_authority`, `key_ownership`, `node_key_registration`,
  `strict_gate_evaluators`, `pr_closed_without_merge`, `squash_commit_two_tasks`,
  `ci_evidence_under_pr_tasks`. Both generators stay byte-reproducible.
- **Reference.** `spec/reference/agatha_ref.py` checks that `parents` is sorted
  and distinct, waits for missing parents before the key check, and adds the
  keys registered by known ancestors to the caller's key table. Without this
  the reference would fail the new structural vectors in `spec/tests`.
- **Core.** Payload models type `delivery.observed.sessions` and
  `evidence.recorded.repo` / `.ref`. The projection checks every `sessions`
  entry as a reference; links each session's task; keeps a PR's state as
  `open`, `merged` or `closed`, with a merge final whatever the order; leaves
  closed PRs out of `tasks.<id>.prs` and the task state; and lists under a task
  the evidence whose commit anchor is in one of the task's PRs (commit anchors
  and `merge_commit`), in canonical order.
- **Inbox** (decision 0038 landed first). A rule violation on a PR closed
  without merge is not open; a rule violation shows its target's evidence (on
  a PR target's commits, or the task target's evidence). `projection_version`
  goes to 2, so nodes rebuild stored projections.
- **Node.** Ingestion emits `pr_closed` (pr anchor only, no commit fetch) for a
  PR seen open and then closed without merge. It defers a commit until every
  trailer session is known, then emits `session` = first trailer and `sessions`
  = all trailers without repeats. `agatha_history` for a task includes commit
  deliveries listing one of its sessions.

## Alternatives considered

- Keep a closed PR in `tasks.<id>.prs` with state `closed`: the resolution says
  it "does not count among a task's PRs"; listing it would give the web two
  meanings for that list. The `pr_closed` event stays in the log.
- Emit a commit as soon as one trailer session is known, listing only the known
  ones in `sessions`: no dangling reference either, but the other tasks would
  lose the link silently, because the commit is never emitted again. Deferral
  shows up in the ingestion report instead.
- Link commit evidence through commit deliveries too, not only PRs: the
  resolution names PRs; a commit outside any PR links no evidence.
- Leave the reference unchanged and check the new structural vectors only in
  core: the reference is the source of the vectors, and `spec/tests` checks it
  against all of them.
- Add `system` to `task.proposed` so connectors can emit it: not part of the
  resolutions; left as a question (connectors are phase 6).

## Consequences

The spec now states what core and node do; spec questions 0001 to 0005 are
closed. A system `task.created` is rejected at receipt, not stored as valid. A
commit whose trailers name a session that never becomes valid on this node
stays deferred. A PR that is closed, reopened and still open keeps state
`closed` until it merges, because there is no `pr_reopened`. Connectors that
sign as `system` cannot propose tasks until `task.proposed` admits them.
