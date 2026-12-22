# 0154. Guided onboarding: Get started, invitations sent again, Add a server (phase 15 task 5)

- Status: Accepted
- Date: 2026-10-29
- Source: Agatha task "Guided onboarding" (`sha256:3c4a8717…`),
  session `sha256:0eee9eed…`.

## Context

Registering the hosted server on 2026-10-29 took about eight steps across the
CLI, drafts posted to the local API by hand, the web app and a fingerprint
compared by eye. An expired invitation meant starting over, and
`agatha key request` needed `--new` without saying so. Phase 15 asks that a new
person create an organization and a project, link a repository and sign a first
decision without documentation.

## Decision

- **Get started (`/start`) holds no progress of its own.** `GET /api/onboarding`
  (`node/src/agatha_node/onboarding.py`) reads six steps from the node's config,
  its drafts and core's projection: organization, project, repository (a
  checkout linked with `agatha repo link`), passkey, agent session, first signed
  decision. Each step is `todo`, `waiting` (drafts wait for a signature) or
  `done`; `current` is the first not done. Leaving and coming back, or another
  tab, lands on the same step. The page polls every 3 s while a step is not
  done, so the commands it shows (linking the checkout, `agatha session start`)
  and an agent's proposal show up without a reload. Nothing here writes: forms
  ask for drafts through the routes that already make them, signed on the
  Register or Sign page, which link back with `back=/start`. A hosted node
  answers `hosted: true`: an organization is founded on its founder's node.
  `agatha init` points at `agatha open start`.
- **Invitations have a node-local record.** `issue_invitation` writes
  `invitations/<sha256 of the code>.json` (team, person, who invited, issued,
  expiry), never the code; redeeming adds `used_ms`.
  `GET /api/t/{team}/invitations` gives each person's latest: `sent`, `used` or
  `expired`. "Send again" is a new invitation: the person, roles and drafts stay
  as they are, so an expired link never means starting over. On a hosted node a
  person sees the invitations they issued only.
- **The invitee's page names the address.** `/api/web/invitation` adds `origin`
  (the page's own origin when the team lists it, else the ceremony origin) and
  `rp_id`, and the page says the passkey works there only.
- **Add a server is a Settings flow over the members view.** Its five steps
  (origin, person with observer role, temporary passkey, the server's node and
  encryption keys, revocation) are read from `MembersView`, which now carries
  the log's `origins`. `team.origin_added` joins the access drafts Settings may
  make (admin only, not an origin already listed). Access events stay one
  passkey prompt each (SPEC section 3, decision 740c4c76).
- **A request token is registered from the web only after "It matches".**
  `POST /api/t/{team}/key-requests {token, matches}` parses and checks the token
  as `agatha key register --presence` does (`keyrequest.check_registration`,
  now shared) and returns person, key and fingerprint; with `matches: true` it
  drafts the `key.registered`, signed by the admin on the Sign page. "It does
  not match" drafts nothing. The Settings drafts route still refuses
  `key.registered` (decision 0066): the token route is the same path the CLI
  takes with the API token.
- `agatha key request` says when `--new` is needed: the passkey it prints was
  lost, deleted, or made for another address, or the admin cannot register it.

## Alternatives considered

- Storing onboarding progress in browser storage or node config: it would drift
  from the log, and a second tab or computer would disagree.
- Recording invitations in the log: they are node-local secrets until used, and
  the log records the passkey once its registration is signed.
- A batch for the server's person and role: SPEC section 3 excludes access
  events from batch signatures.

## Consequences

- A person goes from `agatha init` to a first signed decision with one link and
  the commands Get started shows (`node/tests/test_e2e_onboarding.py`).
- Adding a server needs no hand-posted drafts; a fingerprint that does not
  match drafts nothing (`node/tests/test_e2e_add_server.py`).
- Invitation records stay on the node that issued them; another node of the
  same admin does not see their state.
- The hosted Get started only explains where an organization is founded; a
  first run on the server itself is left to phase 14.
