# 0161. Invitations by email, a first passkey at the first signature, email sign-in links

- Status: Accepted
- Superseded in part: its email sign-in links, by 0179 (sign-in by passkey only,
  decision `a1be013a…`).
- Date: 2026-10-30
- Source: Agatha task "Invite by email, passkey on first signature, one
  admin approval; email sign-in link" (`sha256:5ba4f115…`), session
  `sha256:14db3bfd…`. Implements decisions `9fbbca7d…` (alternative 1: the admin
  invites by email, the person creates their passkey when they first sign, one
  admin approval of `key.registered`; the first passkey never signs its own
  registration) and `a54730ab…` (alternative 1: hosted sign-in by passkey or a
  one-time email link; Google and Microsoft later, with phase 14 SSO). They
  replace `b17b51e3…` and `8c74b8a3…`, signed by mistake with their third
  alternative. Builds on account sessions (0160, decision `5f7c3535…`).

## Context

Adding a developer took a request token, a fingerprint read aloud, and several
separate signatures (0066, 0129, 0154), and a person reached their inbox only
from a device that already held a passkey for that exact host.

## Decision

- **Invitation by email, on a hosted node** (`node/src/agatha_node/invites.py`).
  `POST /api/t/{team}/email-invitations {person, name, role, email}` (a team
  admin) drafts `person.added` and `role.granted` when they are not signed or
  waiting already, records the invitation and mails `<origin>/join#i=<code>`
  (7 days, one use). The Settings page then sends the admin to the Sign page.
- **The invitation record lives on the server**, in the node-wide database beside
  the account sessions (`email_invitations`, SQLite `sessions.db` or the Postgres
  schema `agatha_node`), as the SHA-256 of its code: every admin of the server
  sees it (`GET /api/t/{team}/email-invitations`), and a restart loses none.
  The node-local invitation codes of 0066 and 0154 are unchanged.
- **Person and role stay one passkey prompt each.** Whether they may be batched
  is proposed as decision `e8b629c5…`; until a person signs it, SPEC section 3
  and the catalog (`batch: "replicas"`) hold, and a test pins that the batch
  route refuses them.
- **Joining.** `POST /api/web/join {code}` opens an account session of the
  invited person, a `Login` with no key, once their person and role are in the
  log; before that it answers 409 and leaves the code unused, and the page says
  so and tries again. A session with no key stands while its person holds a
  role (`still_signed_in`); it reads and drafts, never signs.
- **A first passkey at the first signature.** On a hosted node, a signed-in
  person with no presence key in the team who starts a registration
  (`/api/t/{team}/webauthn/register/*`) gets a first passkey: its
  `key.registered` is drafted for the admin who invited them (else the first
  admin who may register it, per core's `person_actions`). A second one waits
  while the first is unsigned. `GET /api/t/{team}/passkey` says `active`,
  `waiting` (for whom) or `none`; the Sign page offers "Create your passkey"
  and checks every few seconds while it waits.
- **One inbox item for the admin.** `GET /api/t/{team}/inbox/{person}` adds
  `registrations`: the waiting `key.registered` drafts of other persons' passkeys,
  with the name the device gave the passkey and the fingerprint of 0129. The
  admin approves with one assertion. The fingerprint stays visible but is not
  read aloud: the link travelled to the invited address.
- **Drafts made before the passkey are rebuilt.** A draft's parents are fixed
  when it is made, and a key signs only events whose causal history holds its
  registration (SPEC section 9). Once an admin's signature registers another
  person's passkey, the node rebuilds that person's drafts on the new heads
  (`drafts.rebase`, sharing `discard`'s rebuild), with new ids.
- **Email sign-in links.** `POST /api/login/email {email}` mails
  `<origin>/join#e=<code>` (15 minutes, one use) when the address is the latest
  one an admin invited a person at who holds a role; the answer is the same for
  any address. `POST /api/login/email/redeem {code}` opens an account session in
  every team of that address. No authority to decide.
- **Mail behind an interface.** `invites.Mailer` with one method, `send(Message)`.
  No provider is configured: per the deployment rule, the provider, its account, domain
  records and secret are created only once the maintainer confirms them. Until then
  `OutboxMailer` writes each message to `outbox/` beside config.toml (mode
  0600). The messages are pinned by a recorded fixture
  (`node/tests/fixtures/email/messages.json`).
- **Web.** `/join` (both links), an email form on the sign-in page, "Invite by
  email" in Settings on a hosted node, "Create your passkey" on the Sign page,
  and "Passkeys to approve" in the inbox; strings in en, es and pt-BR; each new
  screen is in the axe checks.

## Alternatives considered

- **Sending the mail only once the admin signed person and role**: it needs a
  hook after the signature; a link that answers "not signed yet" and stays
  usable is simpler and tells the person what is missing.
- **Opening the session from the invitation before the person is in the log**:
  the account session's check reads the log; a person absent from it reads
  nothing.
- **Signing a draft made before the passkey without rebuilding it**: the event
  is stored invalid (`unknown_key`).
- **A provider's HTTP API now**: not chosen yet; its fixture comes with it.

## Consequences

- An end-to-end API test covers invite, join, inbox without a passkey, the
  passkey at the first signature, the admin's one assertion and the new person's
  signed decision (`node/tests/test_invites.py`).
- Until a mail provider is configured, the operator reads the links from the
  server's `outbox/`; on Render its disk is not persistent.
- The email body is English only.
- A person whose address changes is invited again; the latest invitation's
  address is the one sign-in links go to.
