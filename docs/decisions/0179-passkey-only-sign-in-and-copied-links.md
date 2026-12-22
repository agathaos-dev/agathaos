# 0179. Sign-in by passkey only; invitation and new-device links the admin copies; the pages before signing in in one panel

- Status: Accepted
- Date: 2026-11-02
- Source: Agatha task "Sign-in in the current design; invitations and new-device
  links copied by the admin, no email form at sign-in" (`sha256:6d17567b…`), a
  change the maintainer asked for under the UX v1 freeze (record 0172). Implements decision
  `a1be013a…`, signed with alternative 0. Supersedes the email sign-in part of
  record 0161 (decision `a54730ab…`, alternative 1); the rest of 0161 stands.

## Context

The sign-in page offered "Email me a sign-in link", but no email provider is
configured on any server (0161, deployment rule): the mail went to `outbox/`, where only
the operator could read it, and on Render that disk is not persistent. An admin
read the invitation link from the outbox and sent it by hand. The sign-in page
also kept the old full-width top bar and theme switch (`Shell`), while every page
inside the app uses the sidebar (phase 15 task 17, phase 15 task 25) and the theme lives in
Settings, Appearance.

## Decision

- **Passkey only at sign-in.** `LoginPage` has one button, "Sign in with a
  passkey", and a line of help: ask an admin of the project for a sign-in link.
  No email form. `POST /api/login/email` answers 410 with that reason and mails
  nothing; the route stays so an old page gets a clear error, not a 405.
- **Invitation links are copied.** `POST /api/t/{team}/email-invitations` takes
  `email` as optional and answers with `url`, the `/join#i=<code>` link, which
  Settings, Invitations shows with **Copy link** before **Sign the drafts**. A
  code is stored as its SHA-256, so a link is shown only when it is issued; for
  an older invitation, **New link**
  (`POST /api/t/{team}/email-invitations/{person}/link`) revokes the person's
  open invitation (its `expires_ms` set to now, so it reads as expired) and
  issues a fresh code to the same address. Issuing a new invitation revokes
  the open one too: one open link per person. A used invitation gets no new
  link (409): the member gets a sign-in link instead.
- **A sign-in link for a new device.** `POST /api/t/{team}/sign-in-links
  {person}` (a team admin) issues a one-use link of 15 minutes,
  `/join#e=<code>`, for a member who holds a role; the admin copies it and sends
  it. It reuses 0161's sign-in-link machinery: the `email_links` table and
  `POST /api/login/email/redeem`, which opens an account session in that team.
  The table's `email` column holds the member as JSON, `[team, person]`, which
  no address matches; links mailed before this change name an address and
  redeem to nothing. No new kind of token, no table change.
- **Emailing stays when a provider is configured.** `create_app(mailer=…)` with
  a mailer is an email provider; without one the node uses `OutboxMailer` and
  `GET /api/t/{team}/email-invitations` answers `email: false`, so Settings asks
  for no address. With a provider, Invite a person takes an optional address and
  mails the link, and New link mails the fresh one to the invitation's address.
- **Settings, Invitations has three parts** (asked by the maintainer while this PR was
  in review): Invite a person with Copy link, the invitations with New link,
  and Sign-in link for a new device. Its member list holds every member with a
  role, so it also serves an existing member with no passkey yet: they sign in
  with the link and create their passkey the first time they sign (0161),
  which an admin approves from the inbox. "Add a person", "Waiting for a
  passkey" with "Invite to create a passkey", and the count of newcomers'
  drafts leave the web; those drafts stay on the Drafts to sign page. A local
  node or an organization log has no links to copy (they need a hosted
  project), so Invitations shows the two commands that add a person there,
  `agatha person add` and `agatha role grant`, the path of
  `docs/quickstart/admin-add-a-developer.md`. The API routes
  (`POST /api/t/{team}/drafts`, `/api/t/{team}/invitations`) and the CLI are
  unchanged, and `/invite` still serves `agatha key request --presence`.
- **The pages before signing in in one panel** (`ui.tsx`, `Gate`): sign-in,
  `/join`, `/invite`, `/register` and a local node with no session render the
  logo on a berenjena band, the title, the one action and a line of help in one
  centered panel (`main.gate`), with no top bar, navigation or theme switch. The
  theme follows the system, or the choice kept from Appearance (`main.tsx`
  applies it before the first render). `Shell` and `ThemeSwitch` are removed
  with their styles and strings.

## Alternatives considered

- **Keep the email sign-in link, or fold it under "Other ways to sign in"**
  (alternatives 1 and 2 of `a1be013a…`): not chosen; with no provider the form
  promised mail that never arrived.
- **Keep the invitation code in clear to copy it again later**: a stored code is
  a credential; a digest and New link keep the server's database free of them.
- **Keeping "Add a person" in the web for local nodes**: the maintainer asked for one
  Invitations page; the terminal path is the documented one for a developer
  with a node of their own, and the page shows its commands.
- **A new token kind or table for the new-device link**: the brief asks to reuse
  0161's sign-in links; the JSON subject fits the existing column.
- **Remove `/api/login/email` (404/405)**: a page loaded before the deploy would
  show a bare "Method Not Allowed"; 410 says what to do.

## Consequences

- `node/tests/test_invites.py` pins the copied invitation link, New link revoking
  the old code, the member sign-in link (once, expires after 15 minutes, admins
  only, members with a role only), the 410 and `email: false` without a
  provider. The recorded mail fixture keeps only the invitation message.
- `web/src/App.test.tsx` pins that no page without a session renders the top
  bar; `web/src/invites.test.tsx` that the copy buttons put the right one-use
  URL on the clipboard and that the sign-in page has no email form.
- An admin who loses an invitation link before sending it issues a new one; the
  link of a new-device sign-in lasts 15 minutes, so it is copied when the member
  is ready to open it.
- What leaves the web with no replacement there: a link made in Settings for
  another person to create a passkey at a local node (the node-local
  invitation of 0066). Its API route stays; no CLI command makes one for
  another person.
- `web/src/SettingsPage.test.tsx` pins the three parts on a server and the
  commands on a local node.
- Strings in en, es and pt-BR. No change to the event format.
