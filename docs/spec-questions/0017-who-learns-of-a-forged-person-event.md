# 0017. Who learns that a person event signed with a node key was rejected

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:74252d9b234ac12bf5b3f8a64ecc490a24a15efca19ec53527494a40fad83a5a`,
  alternative 0 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 4 acceptance (decision 0068)
- Pinned by:
  - `node/tests/test_e2e_phase4.py::test_node_key_signed_person_event_is_rejected_end_to_end`;
  - `node/tests/test_api.py::test_invalid_events_are_stored_and_listed`;
  - `node/tests/test_verify.py::test_verify_lists_invalid_events_without_failing`.

SPEC section 8 says "Invalid events are stored and listed, never deleted or
rewritten." It does not say where they are listed, or to whom.

Most invalid events are mistakes. A person event signed with a node key is
different:

- core rejects it with `scheme_not_allowed`, or with `key_class_mismatch` when
  it claims the passkey scheme (`spec/vectors/structural.json`);
- it means that someone who can read a node key on disk tried to act as a
  person: an agent running as the developer, or a compromised machine;
- invariant 4 exists to stop exactly this.

The rejection works, and no state changes. But nobody is told.

## Reading implemented

- The node lists every invalid event in `GET /api/t/{team}/invalid` and in
  `agatha verify`, and `agatha sync` counts what it imported.
- The inbox shows nothing, and the web shows nothing.
- The node never pushes an invalid event. Other nodes see one only when it
  reached them some other way, for example committed into the log by plain git,
  as in the test.

## Questions

1. **Should deciders learn of a rejected person event?** The test's forgeries
   name the node's own person. A forgery could also name another person: a
   decider, an admin.
2. **If so, how?**
   - a. The node that stores one raises a `signal.raised`, with a `system`
     actor of that node, severity 3, and a `reason` naming the event id, the
     person, the key and the rejection reason. Deciders then see it in their
     inboxes (spec 04).
     - Each node that imports the same event from the log raises its own
       signal, so there are duplicates.
     - A node whose key was used is also one of those raising, and a
       compromised node may not raise anything.
   - b. Core's inbox shows rejected person events. But the projection reads
     valid events only (invariant 1, SPEC section 9), so this would change
     what the projection reads, and every node would need to hold the same
     invalid events.
   - c. Only the node's web app lists its invalid events, for admins. There is
     no new event, nothing is shared, and nothing changes in the spec.
3. **The key.** Should a node key that signed a person event be flagged for
   revocation? `key.revoked` is a person event, so a person would sign it with
   a passkey. A signal (option a) could link to that draft.

## Proposal

- Now: (c), a list on the Settings page, for admins.
- Phase 7: decide (a) as part of the threat model, next to spec question 0006
  and the risk of a local process impersonating the signing page. Proposed SPEC
  wording for section 8, after "stored and listed":

  > A node that stores an invalid event whose `actor.kind` is `person` and
  > whose signature key is registered with another key class SHOULD raise a
  > `signal.raised` with a `system` actor, severity 3, naming the event id in
  > `reason`.

  No vector changes for the structural check. A node test would cover the
  signal, including duplicates from two nodes.
