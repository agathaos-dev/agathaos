# 0038. Batch signatures: the types a node keeps out of a batch, and ids that never reach the log

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:0e3bf52c5dca254c32a584172f1e089d25d92b08b2c64a6beab7382cc4aa526f`,
  alternative 1 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 6, batch signing on the node and the Sign page (decision 0113)
- Pinned by:
  - `node/tests/test_passkeys.py::test_batch_refusals` (only the spec's excluded
    types are refused);
  - `node/tests/test_passkeys.py::test_an_assertion_over_another_list_stores_only_the_first_event_invalid`
    (submission stops at the first invalid event);
  - `web/src/SignPage.test.tsx` (what the page lets a person select).

## Ambiguities and the reading implemented

1. **Types beyond those the spec excludes.** SPEC section 3 keeps
   `team.created`, `person.added`, `key.*` and `role.*` out of batches, so that
   access control stays one gesture per event. A `gate.configured` names the
   node keys a gate trusts as evaluators (`data.evaluators`), which is also a
   grant of trust to keys. `decision.superseded` replaces a decision in force.
   - Implemented: the node and the page refuse exactly the spec's types
     (`validate.batch_excluded`); a gate configuration or a supersession can
     share a prompt with other drafts. The review list shows each of them in
     full.
   - Options: (a) as implemented; (b) a node policy that also signs
     `gate.configured` (and perhaps `decision.superseded`) alone, with no
     format change; (c) add `gate.configured` to the spec's excluded types, a
     format change with new vectors (and spec question 0033's catalog field,
     if chosen).
2. **Ids in `batch` that never reach the log.** A batch is not atomic. When an
   event after the first is refused, the events before it are stored with a
   `batch` that names the refused draft and the drafts after it. If the person
   then discards the refused draft, the later drafts are rebuilt with new ids,
   and the published `batch` keeps ids that never appear in the log.
   - Implemented: allowed. Each event verifies alone, and an id is a hash: it
     says nothing a reader can use without the body. With this node a refusal
     after the first event needs a draft that core finds invalid while the
     events before it, under the same assertion, are valid (for example a
     draft made under an older core whose rules changed).
   - Options: (a) as implemented; (b) SPEC section 3 says that ids in `batch`
     need not name events of the log; (c) the node checks every event of a
     batch in a scratch store before storing any, so that a batch is published
     whole or not at all (the format would still allow partial ones).

## Proposed SPEC wording

- Item 1 (c), section 3: "A batch never signs `team.created`, `person.added`,
  `gate.configured`, `key.*` or `role.*`."
- Item 2 (b), section 3: "The ids of `batch` need not all be in the log: an
  event of a batch may be refused, or never published."

## Proposed vectors

- Item 1 (c): one case of `gate.configured` signed with webauthn-es256-batch,
  invalid with `scheme_not_allowed`, in `webauthn_batch.json`.
- Item 2: none (each event already verifies alone, `projection/batch_signature.json`).
