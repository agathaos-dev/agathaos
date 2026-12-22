# 0034. Batch signatures: adopting them in a team, and what one batch may hold

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:ff3808c4086d43969fe393a9dc6082b4942050619571c167e01f04577f830e68`,
  alternative 1 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 6, batch signatures (decision 0106)
- Pinned by: `core/tests/test_validate.py::test_batch_event_verifies_without_the_rest_of_its_batch`,
  `core/tests/test_projection.py::test_batch_is_not_atomic`,
  `spec/vectors/projection/batch_signature.json`

## Ambiguities and the reading implemented

1. **Adoption.** A node whose core predates `webauthn-es256-batch` stores a
   batch-signed event as invalid (`scheme_not_allowed`), and invalid events are
   never rewritten (SPEC section 8). If one node of a team, or the base
   checkout of the `agatha-gate` GitHub Action, still runs an old core when the
   first batch is signed, that node keeps those events invalid for good, and
   its State differs from the others'.
   - Implemented: SPEC section 3 ("Adoption") says a team signs its first batch
     only once every node that reads its log verifies them; decision 0106
     records the release order. Nothing in the log says when that is.
   - Options: (a) as implemented, an operator's rule; (b) an admin-signed team
     setting (for example `team.updated` with `schemes`) that turns batch
     signatures on; nodes refuse to produce batches until it is in force, and
     a node whose core does not know a listed scheme warns; (c) nodes record
     their core version (for example in `session.started` or node key
     registration), and the Sign page offers batches only when every node of
     the team is recent enough.
2. **Events of several teams, or of several persons, in one batch.** Each event
   is verified alone, so a verifier cannot see the other events of its batch:
   nothing stops one assertion from covering events of two teams (each team's
   log holds only its own, verified against its own origins).
   - Implemented: nothing checks it. One person per batch follows from one
     assertion and the key's owner (SPEC section 9, `key_not_owned`); one team
     per batch is left to the node that builds the batch (task 2).
   - Options: (a) as implemented; (b) SPEC section 3: "A node MUST NOT put
     events of several teams in one batch", a rule for producers that no
     verifier can check.

## Proposed SPEC wording

- Item 1 (b), section 3: "A node does not sign a batch for a team whose
  settings do not list webauthn-es256-batch."
- Item 2 (b), section 3: "All events of a batch belong to one team."

## Proposed vectors

- Item 1 (b): a projection vector where a batch signed before the setting is
  in force changes no State, if the setting is made a validity rule; none if it
  only guides nodes.
- Item 2: none (not checkable by a verifier).
