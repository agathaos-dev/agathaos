# Admin checklist: add a developer to a project

What an admin of the project `<project>` (of the organization `<org>`) does
while a new developer follows [second-developer.md](second-developer.md).
Their person id is `p_<name>`; the project's code repository is
`<owner>/<repo>` and its log `<owner>/<log>`. Run the commands on your own
node, with `agatha serve` running. Where a command takes `--project`, it acts
on the repository's project when run in `~/src/<repo>`; pass `--project
<project>` elsewhere.

Each person, role and key event is signed alone, one passkey prompt each:
SPEC section 3 keeps access control out of batch signatures (Agatha decision
`sha256:740c4c76…`, signed with choice 0). The exception is an invitation: a
person and their roles, approved with one prompt (decision `sha256:e8b629c5…`,
record 0163).

## On the hosted server: invite with a link

To give someone access to the hosted server only (read, draft and sign in the
browser), no request token or spoken fingerprint is needed (decisions 0161 and
0179):

- [ ] In **Settings**, **Invitations**, **Invite a person**: their person id,
  name and role. Agatha drafts `person.added` and `role.granted` and shows the
  invitation link: **Copy link** and send it to them by any channel you trust.
  It is shown once; **New link** issues another and the old one stops working.
  Then **Sign the drafts**: on the Sign page, one passkey prompt signs both.
- [ ] When they first sign, your inbox shows "<person> registered a passkey on
  <device>" with its fingerprint. Approve it with one Touch ID if they expect it.
- [ ] A member on a new device with no passkey there, or with no passkey yet:
  **Sign-in link for a new device**, pick them, **Copy link** and send it. It
  works once, for 15 minutes; a member with no passkey creates it the first
  time they sign, and you approve it from your inbox.

Sign-in is by passkey only: nobody can ask for a link on the sign-in page. Once
an email provider is configured on the server, Invite a person also takes an
address and emails the link. The steps below are for a developer with a node of
their own.

## Before they start

- [ ] **GitHub access.** Invite them as collaborators with write access to
  `<owner>/<repo>` and `<owner>/<log>`, after confirming their GitHub username.
- [ ] **Agree on their person id** (`p_<name>`), so their `team join` and your
  drafts name the same person.

## When they send their request token (their step 5)

- [ ] **Add the person with a role.**

  ```bash
  agatha person add --person p_<name> --name <name> --project <project>
  agatha role grant --person p_<name> --role dev --project <project>
  ```

  They draft `person.added` and `role.granted` and print the link to the Sign
  page; sign both there, one after the other. Settings, Invitations shows these two
  commands on a local node; it has no form for them (record 0179).

- [ ] **Register their passkey from the token.**

  ```bash
  agatha key register --presence --person p_<name> --request <token> --project <project>
  ```

  It checks the token and prints a fingerprint; the Sign page shows it too.

- [ ] **Compare the fingerprint out loud with them**, on a call or in person,
  not in the channel that carried the token: whoever controls that channel
  could have swapped the token for their own key. Sign the `key.registered`
  draft only if the fingerprints are identical. If they differ, discard the
  draft and ask for a new request.

- [ ] **Publish.**

  ```bash
  agatha sync --project <project>
  ```

  Tell them they can register their node's keys (their step 6).

## After they sign their node and encryption keys

- [ ] **Wrap the project's content keys for them.** Wait for them to sync, then:

  ```bash
  agatha sync --project <project>
  ```

  Your node wraps each initiative's key for their encryption key. They sync
  again and can read briefs and session summaries.

- [ ] **Check the state.**

  ```bash
  agatha state --project <project>
  ```

  `persons` has `p_<name>`, `roles` has `{"team": ["dev"]}` for them, and
  `keys` has their presence key, node key and encryption key.

## Their first task

- [ ] **Put a task in their queue** (`agatha open board`), with a brief they
  can work from alone.
- [ ] **Review and merge their pull request.** The author never merges. On
  agathaOS, their first pull request's `cla` check waits for their CLA comment.

## A developer in several projects

People belong to the organization (spec 08). To give one person roles in
several projects of `<org>`, add them and their passkey once, to the
organization log (the commands above with `--project <org>`), then draft their
replicas in the projects and sign them in one batch:

```bash
agatha org replicate --person p_<name> --project <project>
```

Grant their role in each project with `agatha role grant --project <project>`.
Their node and encryption keys stay theirs to register (step 6 of their guide).

## When they leave

Remove their GitHub access and revoke their keys (`agatha key revoke`). For
agathaOS, rotating the CI node key and the log's deploy key follows the
decision on risk R3 recorded in Agatha.
