# 0159. One RP ID per team, reached from its other origins by Related Origin Requests

- Status: Accepted
- Date: 2026-10-30
- Source: Agatha task "One signing domain: a single RP ID for every
  Agatha origin (spec change)" (`sha256:6eb02ac4…`), which implements decision
  `sha256:fe6874c9…` (signed, alternative 1; it replaces `sha256:176f1b87…`,
  signed by mistake with alternative 2). Proposal `sha256:15c10eca…` was about
  alternative 2 and no longer applies.

## Context

SPEC section 3 bound a passkey to the host of the origin it signs at. A person
needed one passkey per host (localhost, the Render server, each pilot server),
and buying the product domain later would make everyone register again.
Decision fe6874c9 chose one RP ID for all of Agatha, with the other origins of
an organization allowed through WebAuthn Related Origin Requests (ROR).

What current documentation says (checked 2026-10-30):

- The RP ID's host serves `/.well-known/webauthn`, JSON with an `origins`
  array, as `application/json`. Clients must support at least 5 distinct
  labels, and none is known to support more (passkeys.dev, "Related Origin
  Requests").
- passkeys.dev/device-support lists ROR in Chrome and Edge 128+ (Android,
  ChromeOS, macOS, Windows, Ubuntu), Safari 15+ on macOS, iOS/iPadOS 18+ and
  Firefox 152+ (Android, macOS, Windows, Ubuntu).
- In the assertion, `clientDataJSON.origin` is the caller's origin (W3C
  WebAuthn L3, sections 5.1 and 5.8.1) and `rpIdHash` is the RP ID's hash.

Recorded rather than assumed (`spec/reference/record_ror.py`, output
`spec/reference/fixtures/ror-chromium.json`; Chromium 156.0.8078.4 under
Playwright with the DevTools virtual authenticator, a local TLS server for
both hosts):

- `create()` and `get()` at `https://app.related.test` for RP ID
  `sign.agatha.test` succeed once `https://sign.agatha.test/.well-known/webauthn`
  lists that origin. Chromium fetches the file in `no-cors` mode. The client
  data is `{"type", "challenge", "origin": "https://app.related.test",
  "crossOrigin": false}`, with no `topOrigin`, and `rpIdHash` is
  SHA-256("sign.agatha.test").
- The same request from `http://localhost:7349`, listed too, fails: "fetching
  the .well-known/webauthn resource of the claimed RP ID was successful, but no
  listed origin matched the caller". Origins without a registrable domain are
  skipped (WebAuthn L3, section 5.11.1).

## Decision

- **Event format.** A new admin event, `team.rp_id_added {rp_id}`, is valid
  in team and organization logs and never batch-signed. `rp_id` is a
  lowercase domain name of two labels or more. RP IDs accumulate like origins
  and count from their point in the causal history. The state shows
  `team.webauthn_rp_ids`. `PROJECTION_VERSION` is 15. `rp_id_exists` and
  `rp_id_unregistered` join the authority reasons.
- **Verification** (SPEC section 3): `rpIdHash` is the SHA-256 of the
  origin's host, as before, or of one of the team's RP IDs. The origin must
  still be one of `webauthn_origins`. The well-known file is the browser's
  check: core reads only the log, with no network access (docs/ARCHITECTURE.md,
  invariant 3).
- **Old keys.** Nothing changes for a passkey of an origin's host. It verifies
  its past events and keeps signing where it was created; nothing in the log
  is rewritten.
- **Node.**
  - Ceremonies use the team's latest RP ID at origins with a registrable
    domain, and the host elsewhere.
  - A registration verifies with the host or a team RP ID; the credential map
    records which.
  - A hosted node whose host is a team's RP ID serves `/.well-known/webauthn`.
  - `agatha team rp-id --add` drafts the event.
  - Login on a hosted node (`login.py`, account sessions of phase 15 task 11) uses the
    team's RP ID the same way; the one-button sign-in uses an RP ID every team
    on the node has, and the host otherwise.
  - The server's organization batch uses an RP ID every log shares.
- **Vectors.**
  - `webauthn.json`: a related origin signs under a team RP ID (valid), or
    under an RP ID that is not the team's (`webauthn_rp_id`).
  - `structural.json`: four malformed RP IDs.
  - `projection/team_rp_ids.json`: authority, `rp_id_exists`,
    `rp_id_unregistered`, and the old key still signing.
  - `projection/related_origin_recorded.json`: the Chromium recording.

## Alternatives considered

- **Alternative 0:** keep one RP ID per host. Rejected by the decision.
- **Alternative 2:** sign only at the RP ID's domain and hand it the ceremony
  from the other origins. A first version of this PR built it before the
  decision was corrected. It avoided ROR but cost a pop-up per signature.
- **One RP ID per team, declared in `team.created`.** Existing teams would
  still need an event, so the event alone covers both cases. A genesis field
  can come later.
- **Checking `/.well-known/webauthn` in core.** That would need the network
  in the projection, so it was not done.

## Consequences

One passkey per person signs at every origin of a team that has a
registrable domain, once the team adds the RP ID and its host lists the
origins.

### Switching once the domain is bought

1. Serve the server at the domain's host, say `https://agathaos.com`
   (`AGATHA_ORIGIN` on the server, or `agatha hosted --origin`).
2. An admin adds that origin and the RP ID to each project and organization
   log, signing each draft:

   ```bash
   agatha team origin --add https://agathaos.com
   ```

   ```bash
   agatha team rp-id --add agathaos.com
   ```

3. Other hosted origins of the organization, the Render one included, are
   listed automatically by the node at `agathaos.com` in
   `/.well-known/webauthn`. Keep them to 5 distinct labels.
4. Each person creates one passkey for `agathaos.com`: a key request on the
   hosted node (`agatha key request --presence --person p_<name>`),
   registered with a passkey that already works (decision 0129).
5. Old passkeys keep working where they were made. Revoke them once nobody
   uses them.

### Not covered

- `http://localhost` cannot use the RP ID: browsers skip origins without a
  registrable domain. A local node keeps its localhost passkeys. Serving the
  local node at a registrable name (for example a `*.agathaos.com` name
  resolving to 127.0.0.1, over HTTPS) is a separate decision.
- `team.created` and `organization.created` carry no RP ID: a log adds it
  right after its creation.
- Safari and Firefox were not recorded, only read from passkeys.dev.
