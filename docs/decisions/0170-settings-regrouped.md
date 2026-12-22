# 0170. Settings regrouped into sections of one kind of action (phase 15 task 21)

- Status: Accepted
- Date: 2026-11-01
- Source: Agatha task "Settings regrouped: Members, Invitations, Gates,
  Organizations and Setup; CLI text moved to help" (`sha256:473082cc…`),
  session `sha256:22feae53…`. The maintainer chose the task on 2026-11-01 (UX v1 closing
  round, part A).

## Context

After a cognitive-load review (2026-11-01), Settings → Team was the heaviest
screen of the app: about eight kinds of action, roles shown twice, your own keys
repeated from My account, waiting drafts repeated from Drafts. Phase 15 task 21 splits it
into Members, Invitations and Gates, makes Organizations a section, merges
Connections and Repos into a read-only Setup, and folds the long CLI text.

## Decision

- Sections at `/settings/<section>`: `account`, `members`, `invitations`,
  `gates`, `organizations`, `setup`, `appearance`. All but My account and
  Appearance are admin-only, as Team, Connections and Repos were.
  `/settings/team`, `/settings/connections`, `/settings/repos` and
  `/organizations` redirect in the web app (`redirectPath`), and the node keeps
  serving them so a bookmark still lands; the Sign page still names a draft's
  origin with its three kinds (My account, Setup's Connections, everything else
  as Settings), so `SignPage.tsx` is unchanged.
- Members drops only your own **passkeys** (listed, added and revoked in My
  account). Your computers and encryption keys stay on your member card: My
  account does not list them, and dropping them would leave no web path to
  revoke your own node key.
- A member's roles are shown once, each with its revocation; the fold keeps the
  id, granting a role and the keys.
- Invitations lists the members who can be sent a link: not you, with
  `key.registered` allowed, and without an active passkey or with an invitation
  sent. Drafts waiting about members (in Members) or newcomers (in Invitations)
  are one line with their count and a link to Drafts.
- The Organizations form shows the founder instead of asking for it when the
  node acts as one person. A node with no log yet knows no person (the first
  run), so there the field stays; a node acting as several persons offers them
  in a list. Get started and Settings render the same `OrganizationForm` and
  `ProjectForm` (OrganizationsPage.tsx).
- Organizations is hidden from the sidebar of a hosted node, and the section
  says organizations are created on a local node: the server creates none.
- Setup says once that it is read-only; each part's commands are folded under
  "How to set it up". Gates has no page intro: each log's GatesSettings already
  says what a gate is.

## Alternatives considered

- Removing every key of yours from Members, as the brief reads literally: would
  lose revoking your own computer key from the web.
- Keeping the person id input in the Organizations form, prefilled: still asks
  the person to check a field they cannot meaningfully change.
- Renaming the Sign page's origin kinds to the new sections: touches
  `SignPage.tsx`, owned by phase 15 task 23 in the same round; the texts were made
  generic ("made in Settings", "Back to Settings") instead.

## Consequences

- Each Settings section holds one kind of action; old bookmarks still land.
- The Sign page's origin texts are generic for the admin sections; naming the
  exact section there is a follow-up once `SignPage.tsx` is free.
- A person who is admin nowhere can create an organization only through Get
  started, as Organizations is an admin section.
