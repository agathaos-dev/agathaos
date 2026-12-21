# 0036. Person drafts on the node, a local credential map and one-use web codes

- Status: Accepted
- Date: 2026-10-22
- Source: dogfood Block A worker session, from the plan approved by Luis Fuentes; for review in the PR

## Context

A person event must be signed by a passkey in a browser (invariant 4,
`docs/specs/04-decisions-inbox.md`). The person starts most actions in the
terminal (`agatha decision sign ...`) and the browser only signs. Checked on
2026-10-22:

- W3C Web Authentication Level 3 (Recommendation, 2026-08-25): `getPublicKey()`
  returns the DER SubjectPublicKeyInfo of the credential and user agents MUST
  return it for ES256 (section 5.2.1.1); registration checks are section 7.1;
  `residentKey: "required"` and `userVerification: "required"` are in
  `authenticatorSelection`; the RP ID must be a host, not an IP address.
- An event carries the key id, not the WebAuthn credential id the browser needs
  for `allowCredentials`.
- The node API takes writes with a bearer token stored in `config.toml`.

## Decision

- **Drafts.** The node builds the whole body of a person event (`format`,
  `team`, `type`, `actor`, `clock`, `parents`, `data`), validates `data` with
  core's model, and keeps it as a file: `teams/<team>/drafts/<hex>.json`, or
  `pending/<team>.json` for a team creation before the team exists on the node.
  Drafts are not events and never enter the store or the log; a signed draft
  becomes an event only when the node stores it (core verifies the assertion,
  invalid ones are stored and flagged like any event).
- **Order.** `parents` = the store's heads not already covered by earlier
  drafts, plus the team's previous unsigned draft; `clock` per spec section 8
  with the node as `clock.node`. The id is fixed at creation, so the CLI and the
  page show the same short id (first 8 hex digits). A draft whose parent is an
  unsigned draft cannot be signed (409): drafts are signed in the order they
  were made, and a draft made after another (a task after its initiative, an
  initiative after the founder's `decider` grant) has it in its causal history.
  Discarding a draft discards later drafts that name it in their data and
  rebuilds the other later drafts on top of what is left (their ids change).
- **Registration.** Creation options: RP ID = host of the team's first origin
  (`localhost`), `alg -7` only, discoverable credential and UV required,
  attestation `none`, a random 16-byte user handle per registration (so a new
  passkey never replaces another one for the same person). The node checks
  `webauthn.create`, the challenge it issued (one use, 5 minutes), the origin
  against the team's `webauthn_origins`, no cross-origin, `rpIdHash`, UP, UV,
  AT, BS without BE, the attested credential id, and that the attested COSE key
  (ES256, P-256) equals the SPKI point from `getPublicKey()` (its last 65 bytes).
  Attestation proves nothing (`none`); authority comes from UP and UV, which
  core requires on every signature.
- **Key ids.** `k_<person>_<8 hex of SHA-256(credential id)>`.
- **Credential map.** `config.toml` `[credentials.<credential id>]` = `key`,
  `person`, `public_key`: local to the node, never in the log, no spec change.
  Sign options list the credentials of the draft's person whose key is a
  presence key registered and not revoked in the projection.
- **Team founding.** The signed `team.created` is checked in a scratch store;
  only a valid one writes the team config, stores it, clones the empty log
  remote and pushes it, and queues the founder's drafts: `role.granted`
  `decider` and `dev` (the founder holds `admin`, spec question 0004) and the
  node's `key.registered`. The log remote must have no `main` yet; the CLI and
  sign options check it before the Touch ID. A failed founding signature is not
  stored anywhere: there is no team store yet, and the creation can be signed
  again.
- **One-use codes.** The CLI writes `web-codes/<SHA-256 of code>.json` (15
  minutes) and prints `http://localhost:7340/<page>#c=<code>`. The fragment is
  never sent to the server; the page exchanges it once at `POST
  /api/web/session` for an in-memory session token (1 hour) that reaches only
  the draft and passkey routes. The API token never leaves `config.toml`.
- **`task create --from-proposal`** copies the proposal's initiative and title
  and records `proposal` (extra field, allowed by the payload models; the
  projection does not read it yet).
- **Pages.** `agatha serve` binds 127.0.0.1 and ::1 so `localhost` answers in
  every browser; the page moves itself from an IP address to `localhost`;
  responses carry a CSP with `frame-ancestors 'none'` and no referrer.

## Alternatives considered

- The web page builds the event body (as in spec 04, step 1): the browser would
  need the heads and clocks, and the CLI could not print the id the person is
  about to sign. The node already builds agent events the same way.
- Drafts in the SQLite store: the store is append-only by design (triggers);
  drafts are mutable and discardable.
- Parents = only the store heads: a task drafted before its initiative is
  signed, or an initiative before the `decider` grant, would be invalid by
  authority forever.
- Credential ids in `key.registered`: a spec change for data only this node
  needs; asked to avoid it.
- Passing the API token in the URL: it would sit in browser history and grants
  every write; a one-use code in the fragment does neither.
- A WebAuthn library (`webauthn`, `fido2`): registration with attestation `none`
  needs about sixty lines and core already verifies assertions; no new
  dependency.

## Consequences

- The person compares the short id between terminal and page; spec question
  0006 records what that check covers and what it does not.
- Drafts are per node: a draft made on one computer is signed on that node.
- Phase 4's inbox can list agent proposals next to these drafts and reuse the
  same signing routes.
