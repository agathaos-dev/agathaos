# 0066. A second passkey, invitations and the Settings view

- Status: Accepted
- Date: 2026-10-23
- Source: Agatha session `sha256:8801bd57…` on task "A second passkey and
  other people from the web"
  (`sha256:b9de8b22d4583dd89f7cc05a0a33bdba230aeb1395c7fd83d9eb16d21944db41`),
  from the brief of the orchestrating session; for review in its PR. It
  extends decisions 0036 (drafts, credential map, one-use codes) and 0058/0060
  (core reads, node views, drafts signed on the Sign page), and changes no
  event format, State document or projection, so no Agatha decision was
  proposed.

## Context

The team has one person with one passkey (`docs/dogfood/risks.md`, R2): if it
is lost, nobody signs person events again, so no roles, keys or decisions. The
node could register a second passkey (`/api/t/{team}/webauthn/register/*`),
but no page offered it. Phase 4 also needs other people from the web: adding a
person, granting roles, and registering their passkey. Spec 06 lists a
Settings view with members, roles and keys.

The catalog and spec section 9 fix who signs what: `person.added` and `role.*`
need `admin` (a team admin for persons, an admin of a covering scope for
roles); `key.registered` of a presence key is signed by its person (catalog
role `owner`) or a team admin; `key.revoked` likewise. A person's first passkey
cannot sign its own registration (the signing key must already be registered),
so an admin signs it. Every person event is signed with a passkey through a
draft and the Sign page (CLAUDE.md, invariant 4); agents reach no `role.*` or
`key.*` (invariant 5).

WebAuthn: W3C Web Authentication Level 3 (Recommendation, 2026-08-25) says a
Relying Party SHOULD list the account's credentials in `excludeCredentials`,
so an authenticator that holds one makes none, and the client throws
`InvalidStateError` when it does; the client skips authenticators whose
attachment differs from `authenticatorSelection.authenticatorAttachment`. The
RP ID is the exact host of the origin (spec question 0002): `localhost` for
the local node. Tests use Chrome DevTools Protocol `WebAuthn` virtual
authenticators through Playwright 1.64.0 (pinned), one per browser context.

## Decision

- **Core reads the members** (new pure module `agatha_core.members`, in
  `PURE_MODULES`): `members` (persons with roles per scope and keys: class,
  node, registration, revocation, `active`), `presence_keys`, and what a
  person may sign at the end of the log, per spec section 9: `team_actions`
  (`person.added` for a team admin), `role_scopes` (the team for a team admin,
  plus the initiatives where they hold admin), `person_actions`
  (`key.registered` of a member's passkey: the member, or a team admin),
  `key_actions` (`key.revoked`: the key's person or a team admin). Each needs
  the signer to have a registered, unrevoked passkey. Revocation warnings:
  `key_revocation_warnings` (`last_presence_key` when the person keeps no
  other passkey, then `no_admin_left` / `no_decider_left` when nobody else
  holding that role in the team keeps one) and `role_revocation_warnings`
  (the same two codes when revoking the last such signer's team role).
- **The node serves Settings** (`agatha_node.members`): `GET
  /api/t/{team}/members` with core's reads plus local facts that derive
  nothing (a node or encryption key of this node; a passkey in this node's
  credential map; scope titles; waiting access drafts). `POST
  /api/t/{team}/drafts` accepts `person.added` (person ids `p_<name>`, not a
  member yet), `role.granted` (also for a person whose `person.added` is still
  a draft: drafts are signed in order), `role.revoked` and `key.revoked`,
  checked with core; a repeat of a waiting draft is refused. `key.registered`
  is never drafted from data: a presence key comes from a verified
  registration, a node or encryption key from `agatha key register`. A
  revocation draft's context carries the key's person and class and core's
  warnings, so the Sign page shows them.
- **A second passkey.** Registration options for a team on this node list the
  person's registered, unrevoked passkeys on this node in `excludeCredentials`.
  The page offers "Add a passkey in this browser" (a security key, or another
  store of the browser) and "Add a passkey on another device" (an invitation
  for oneself). The draft is `key.registered` of the node's person, signed on
  the Sign page with a passkey already registered. The credential map learns
  the credential at once; core signs with it only once its registration is in
  the log.
- **Invitations.** `POST /api/t/{team}/invitations {person}` (API token or web
  session) issues a one-use code bound to `{team, person, invited_by}` for a
  member the node's person may register a passkey of (core's
  `person_actions`), and answers `<origin>/invite#c=<code>` (15 minutes, like
  every code). `POST /api/web/invitation` exchanges it for an invitation
  session (in memory, 1 hour) that reaches only `POST
  /api/invitation/register/options|verify`, once; an invitation code opens no
  web session and a plain code no invitation. For another person the options
  ask for a `cross-platform` authenticator, so their passkey goes to their own
  security key or phone and not into this computer's keychain. The
  `key.registered` draft's actor is the node's person (an admin for another
  person's first passkey); the invitee's page says who signs it and its short
  id. Registration ceremonies are keyed by team and person, so an admin's own
  ceremony and an invitee's do not collide.
- **Web.** `/settings` (members, roles, keys; add passkey; add person with a
  role; grant and revoke roles; revoke keys after an inline confirmation that
  shows what the revocation does and core's warnings; invitation links) and
  `/invite` (exchanges its own code; creates the passkey). `agatha settings`
  prints a one-use link to Settings. The Sign page links back to Settings.
- **Tests.** Core authority tests (who may add, grant, register, revoke; the
  last-key and last-signer warnings); node tests (members view, access drafts
  and refusals, second passkey and its exclusion, invitations and their
  isolation); vitest for both pages; a Playwright e2e with the founder's two
  devices (platform passkey and USB security key, one context each) and the
  invitee's security key.

## Alternatives considered

- **The browser builds `key.registered` or `role.*` bodies**: rejected for the
  same reasons as in decision 0036 (heads, clocks and the short id belong to
  the node).
- **An invitation as a web session**: it would give the invitee the drafts,
  discards and summaries of the node's person. A separate, single-purpose
  session reaches only the registration.
- **The invitee signs their own first key**: impossible, the signing key must
  be registered in the event's causal history (spec section 9).
- **Warnings computed in the node or the browser**: they read authority over
  the State, so they belong in core (invariant 1), next to the readers'
  other reads.
- **A node serving several persons** (drafts and sessions per person): a
  larger change of the node model (`TeamConfig.person`), not needed for R2;
  left as a limit.
- **A recovery mechanism when every admin passkey is lost**: a spec change
  (`docs/spec-questions/0016-recovery-when-no-admin-can-sign.md`).

## Consequences

- Risk R2 has its mitigation from the web; the backup passkey itself is
  Luis's step (`docs/dogfood/setup.md`, "Backup passkey"). What a team does if
  every admin passkey is lost is spec question 0016.
- The drafts route now serves the inbox, the Decision and Task views and
  Settings; its refusals for other person types are unchanged.
- As before this decision, any local process holding the API token can run a
  registration and leave a `key.registered` draft of a key it controls;
  attestation `none` proves nothing about the authenticator. Only the person
  signing stops it, so the Sign page now says to sign a passkey registration
  only right after the passkey was created for that person (spec question 0006,
  risk R1).
- Limits today (both addressed since: a first passkey on the person's own
  node by decision 0129, passkeys learned from the log by decision 0130):

  - **One person per node.** A node makes drafts for its own person only. A
    person registered through this node (an invitation) has their key in the
    log but signs on a node of their own.
  - **One computer.** A node asks the browser only for credentials in its own
    map. A passkey created at `localhost` is scoped to RP ID `localhost`, so a
    security key or a synced passkey would work at another computer's
    `localhost` too, but that node does not know the credential id yet: the
    second-computer work (phase 4, risk R2's related limit) must let a node learn
    it (for example a discoverable-credential assertion matched against the
    registered keys of the draft's person).
  - **Phones over hybrid** (QR code) for RP ID `localhost` were not tested; a
    security key is the backup that works today.
