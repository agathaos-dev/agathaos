# 0137. Adding a WebAuthn origin to a team

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha task "Add a WebAuthn origin to a team (spec and core)"
  (`sha256:48244011…`), session `sha256:f7e4a421…`. Implements the signed
  WebAuthn-origins decision (`sha256:0640d001…`, alternative 1).

## Context

- **Origins were fixed at creation.** `team.created` lists
  `webauthn_origins`, and SPEC section 3 accepts an assertion only at one of
  them. agathaOS's team lists only `http://localhost:7340`, so nobody could
  sign at `https://app.<domain>`.
- **The WebAuthn-origins decision chose a new admin event**, add-only, never batch-signed, counted
  from its point in the causal history like keys.

## Decision

- **`team.origin_added {origin}`**: person actor, catalog role `admin`, in
  both catalogs. `origin` has the form clientDataJSON gives it: `http(s)://`,
  a lowercase host, an optional port, nothing else (`data_invalid`
  otherwise). A batch never signs it.
- **Two checks, like keys.** On receipt, the store counts the origins of
  every structurally valid `team.created` and `team.origin_added` in the
  event's causal history (`webauthn_origin` otherwise). In the projection, a
  person event's assertion origin must come from `team.created` or from an
  addition valid by authority in its history (`origin_unregistered`). An
  addition of an origin already there is `origin_exists`.
- **The RP ID stays the origin's host**, for every origin (spec question
  0002, decision 0040). Passkeys made at `localhost` keep signing there; a
  person signs at the new host with a passkey created there, registered with
  `key.registered` signed by a passkey that already works.
- `team.webauthn_origins` in the State lists the team's origins and then the
  added ones in canonical order. `PROJECTION_VERSION` is 13.
- Vectors: `projection/team_origins.json`, two malformed origins in
  `structural.json`, and `excluded_team_origin_added` in
  `webauthn_batch.json`.

## Alternatives considered

- **RP ID the host or a registrable suffix of it** (the task brief's
  wording). Rejected for now: it reverses spec question 0002, the signed WebAuthn-origins decision
  rationale keeps the host, and checking "registrable" needs the Public
  Suffix List inside `core/`, which is outside data the projection may
  depend on. Proposed as an Agatha decision.
- **Checking origins only in the store.** The store cannot see authority, so
  an addition by a non-admin would have widened where person events verify.
- **Rejecting `http://` except for localhost.** Left to browsers, which
  refuse WebAuthn outside a secure context; the format keeps the origin
  as the client writes it.

## Consequences

- An admin can open signing at `https://app.<domain>` without a new team;
  every node verifies the same events, whatever order they arrive in.
- Stored projections of version 12 are rebuilt.
- Each person needs one passkey per host. The login flow registers it.
- Removing an origin, and RP IDs that are a suffix of the host, need decisions
  of their own.
