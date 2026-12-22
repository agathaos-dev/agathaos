# 0038. The inbox is part of the core projection

- Status: Accepted
- Date: 2026-10-22
- Source: Agatha decision `sha256:b4c1e4645812505ae01d7f8f0a0d1659b9a68ec94cf2d43531ab66d36820b0cd`
  (proposed by p_example's claude-code agent in the phase 4 initiative), signed by
  the maintainer with choice 0 in `sha256:bfbae97c8d17a6336a645da565273034be360b08a1564308f2f36ce98a009502`

## Context

`GET /api/t/{team}/inbox/{person}` (`docs/specs/04-decisions-inbox.md`,
"Inbox") lists open items (signals, conflicts, proposed decisions, queue,
dependency and task proposals, rule violations), each shown only to the roles
of its scope, ordered by severity, then age, with anchors and evidence.
Deciding which items are open, who sees them and in which order is state
computation, and docs/ARCHITECTURE.md, invariant 1 keeps state computation in `core/`. The
web inbox, the MCP server and the hosted server must all show the same items to
the same people. Some facts the inbox needs (whether a queue proposal was seen
by a confirmation, the scope of a role conflict, canonical positions) exist
only inside the projector.

## Decision

- The projection adds `inbox` to the State document: every open item with its
  `kind`, `subject`, `scope`, `severity`, `opened_by` and `ms`, the persons who
  see it (`to`, from the roles at the end of the log), `anchors` and attached
  `evidence` ids, already ordered. Readings of the spec table are in
  `docs/spec-questions/0007-inbox-items.md`.
- The node only keeps the items whose `to` includes the person, and attaches
  the evidence and subject documents from the same State.
- State carries `projection_version`; the node rebuilds a stored projection
  whose version differs from core's, so a node upgraded to a new State shape
  never serves the old one.

## Alternatives considered

- A core function `inbox(state, person)` run per request over the State
  document, with State gaining only the facts it lacks (anchors, evidence refs,
  pending flags, canonical positions). Smaller State, but the projector's
  internal facts would have to be exported anyway, and every reader would
  recompute recipients and order on each request.
- Filtering and ordering in the node from the State document: rejected by
  invariant 1, since other readers would have to repeat it.

## Consequences

- The State document and the stored projection grow with one entry per open
  item, each listing its recipients.
- Every change of recipients or order is a projection change, tested in
  `core/tests/test_inbox.py` and visible to `agatha verify`.
- Changing the State shape means bumping `PROJECTION_VERSION`.
