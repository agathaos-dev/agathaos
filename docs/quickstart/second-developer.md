# Quickstart: join a project as a developer

This guide takes you, on your own machine, from installing the tools to
delivering your first task taken from Agatha. Follow it in order. The steps
only an admin can do are in [admin-add-a-developer.md](admin-add-a-developer.md);
the project's admin follows that checklist alongside you. An organization that
does not exist yet starts with [new-organization.md](new-organization.md).

Conventions: replace each placeholder everywhere.

| Placeholder | What |
| --- | --- |
| `p_<name>` | your person id, for example `p_ana` |
| `n_<name>_<machine>` | your node, for example `n_ana_mac` |
| `<admin>` | the admin who adds you, by name |
| `<org>` | the organization, `org_<slug>` |
| `<project>` | the project you join, `tm_<slug>` |
| `<owner>/<repo>` | the project's code repository on GitHub |
| `<owner>/<log>` | the project's log repository on GitHub |

## Invited to the hosted server

If an admin invited you to the project's hosted server (decisions 0161 and
0179), you only need a browser there: open the link they sent you (it works
once, for 7 days). If it says your invitation is not signed yet, try again once
the admin has signed it. You land in your inbox and can read and draft at once.
The first time you sign, the Sign page offers **Create your passkey**; the admin
approves it from their inbox, and then you sign. On another device with no
passkey there, ask an admin for a sign-in link for a new device: it works once,
for 15 minutes. The rest of this guide is for working on the code with your own
node.

## What you are joining

Agatha is a shared, signed, append-only event log that AI agents and people
read and write. Agents propose and execute; people decide by signing with a
passkey. Your project's repositories are tracked by its Agatha project, so the
tasks you take, the sessions you start, your commits and your pull requests are
all recorded there. Each person runs a local node; the log's git repository is
the only thing the nodes share.

## 1. Prerequisites

- macOS or Linux, with `git`.
- [`uv`](https://docs.astral.sh/uv/) 0.13.4 or later (`uv --version`).
- Node 24 with pnpm 12. If the corepack shim cannot run pnpm 12, use
  `npx -y pnpm@12.14.0` wherever this guide says `pnpm`.
- The Rust toolchain, only if you work on the scanner (`scanner/`).
- [`gh`](https://cli.github.com/) logged in (`gh auth status`). The node uses
  `gh auth token` to read pull requests and CI runs.
- Write access to `<owner>/<repo>` and `<owner>/<log>`. `<admin>` sends the
  GitHub invitations; accept them. Check that the log is reachable over SSH without
  prompts:

  ```bash
  git ls-remote git@github.com:<owner>/<log>.git
  ```

- A passkey-capable authenticator: Touch ID or Windows Hello with the
  browser's passkey store, or a FIDO2 security key.
- A Claude account with Claude Code (the desktop app or the CLI).

## 2. Two clones: development and runtime

You keep two clones:

- **The development clone** of `<owner>/<repo>`, where you and your agents
  work, always in worktrees. This guide uses `~/src/<repo>`.
- **The runtime clone** of Agatha, `~/.agatha/runtime`, pinned to a commit of
  its `main`. It runs your `agatha serve`, CLI, hooks and MCP server. Nobody
  develops in it: the signing page and the drafts it signs must come from
  reviewed code, not from whatever branch a development clone has checked
  out. [`docs/install.md`](../install.md) explains why and how to update it.

```bash
git clone git@github.com:<owner>/<repo>.git ~/src/<repo>
```

Install Agatha in the runtime clone and make a bare `agatha` in your shell
point at it: follow [`docs/install.md`](../install.md), "Install", then
come back here. Check with `agatha --version`.

## 3. Your node

```bash
agatha init --node n_<name>_mac
```

It creates the node key and `~/.agatha/config.toml`. Never edit anything under
`~/.agatha` by hand.

Then start the daemon in its own terminal tab and **leave it running** from
now on:

```bash
agatha serve
```

It must listen on port 7340: the project's WebAuthn origin is
`http://localhost:7340`, so passkeys only work there. It prints `serving on
http://localhost:7340` and the web app's folder, which must be
`~/.agatha/runtime/web/dist`. Always open its pages at `localhost`, never at
`127.0.0.1`. If the port is busy, `serve` refuses to start; find the other
process with `lsof -nP -iTCP:7340 -sTCP:LISTEN` and never sign on a page it
serves.

## 4. Join the project

```bash
agatha team join --log-remote git@github.com:<owner>/<log>.git --person p_<name>
```

It clones the log and imports it, in the organization the log names: your node
makes a node key for that organization only. Until the admin has added you, it warns
that you are not a member, hold no role and have no passkey, and prints the
next step. That is expected.

## 5. Request your passkey

```bash
agatha key request --presence
```

Your browser opens your own node's page. Create your passkey there (Touch ID
or your security key). The page shows a **request token** and its
**fingerprint**; running the command again prints both.

1. Send the token to `<admin>`, over any channel (chat, email).
2. `<admin>` adds you to the project, grants you the `dev` role and registers your
   passkey from the token. Their command prints a fingerprint.
3. **Compare the fingerprints out loud, on a call or in person**, not in the
   chat that carried the token. They must be identical. If they differ, `<admin>`
   does not sign and you request again with `agatha key request --presence
   --new`.

Wait until `<admin>` says they have signed the registration.

## 6. Register your node's keys

```bash
agatha sync
```

```bash
agatha key register --node --encryption
```

It drafts two `key.registered` events, this node's signing key and its
encryption key, and opens your Sign page (`agatha sign` prints its URL
again). Sign each draft with the passkey you just created: key and role
events are signed one by one, never in a batch (SPEC section 3). The node
key lets your agents' events count as yours; the encryption key lets your
node read the project's encrypted briefs and session summaries.

Then, in this order: you sync, `<admin>` syncs (their node wraps the initiatives'
keys for your encryption key), and you sync again.

```bash
agatha sync
```

Check: your inbox opens (it needs a member with a passkey), and `agatha
content status` shows that this node holds keys for the project's content.

```bash
agatha inbox
```

```bash
agatha content status
```

## 7. Link the repository and install the hooks

From the development clone:

```bash
cd ~/src/<repo> && agatha repo link
```

It links `github.com/<owner>/<repo>` from `origin` (the clone already has
`.agatha/repo.toml`, which names `<project>`; this registers it with your node
for ingestion).

```bash
agatha hooks install --tool claude-code --path ~/src/<repo> --command ~/.agatha/runtime/.venv/bin/agatha
```

It merges Agatha's hooks into `.claude/settings.local.json` (not committed)
and registers the `agatha` MCP server in Claude Code's local scope for this
clone. If `claude` is not on your `PATH`, it prints the `claude mcp add`
command to run yourself. Check from `~/src/<repo>`:

```bash
claude mcp get agatha
```

It shows `Scope: Local config` and the runtime's `agatha`.

```bash
agatha hooks install --tool git --path ~/src/<repo>
```

It installs the `prepare-commit-msg` hook that adds the `Agatha-Session`
trailer to your commits. It lives in `.git/hooks`, so it applies to every
worktree of the clone.

## 8. Take your first task

1. **Check the node.** `curl -s http://localhost:7340/api` answers with
   `<project>` among `"teams"` and `"web":true`.
2. **Open a new Claude Code session with a worktree** on `~/src/<repo>`
   (in the desktop app, a new session with a worktree; otherwise `git
   worktree add` from an up-to-date `origin/main` and start `claude` there).
   Never change the branch of the main clone.
3. **The SessionStart hook offers the next task of your queue**, with its
   brief, or lists the open tasks. It never starts a session by itself. If
   you see neither, the hooks are not installed: go back to step 7. You can
   also see your queue in the web app (`agatha open board`) or with the
   `agatha_my_queue` tool.
4. **Start the session** on the task `<admin>` gave you: ask Claude to call
   `agatha_start_session` with the task id. From then on your commits carry
   `Agatha-Session: <id>`; check the first one with `git log -1`.
5. **Read the task** with `agatha_task_context`: its brief and acceptance
   criteria, the decisions it implements, open questions, earlier sessions
   and their summaries, and discarded attempts.
   [continue-a-task.md](continue-a-task.md) is the guide for this part.
6. **Open a pull request to `main`**, with CI green on a branch up to date with
   `main`.
7. **End the session** with `agatha_end_session` and a summary of what was
   done, what was discarded and what is left. The next person reads it in
   `agatha_task_context`.

## 9. How a pull request is merged

- **A maintainer merges, never the author.** `<admin>`, or the session they
  orchestrate, merges.
- **`agatha-gate`**, where the repository runs it, evaluates Agatha's merge
  gate on the pull request. A red gate means the change breaks a signed rule;
  its annotations name the file and line. Fix the code; never work around the
  check.
- After the merge, your node's ingestion marks the task `done` within a few
  minutes.

## Day to day

- `agatha inbox`: your open items, and the URL of the inbox.
- `agatha sign`: drafts waiting for your passkey.
- `agatha open board` (or `inbox`, `history`, `settings`, or a task,
  decision or initiative id): that page, signing the browser in once (30 days
  from the last use, every tab).
- After a merge into Agatha's `main`, update the runtime clone and restart
  `serve` ([`docs/install.md`](../install.md), "Update").

## One node, two organizations

One machine can work for two organizations at once, for example on a
repository of Globex and on a repository of Acme. You keep one node
(`agatha init` once, one `agatha serve`) and join each project with step 4,
with the person id that organization gave you: the same human in two
organizations is two persons, with their own passkeys and node keys (spec 08,
"Model"). Steps 5 to 7 are done once per project, each with its own admin.

- **Keys.** Your node keeps one node key and one encryption key per
  organization, under `~/.agatha/keys/<org>/`, created when you join its first
  project. Neither organization ever sees the other's public key, and revoking
  one leaves the other untouched.
- **Which project a command acts on.** Every command, hook and MCP server
  resolves it the same way, first match wins: `--project`, then
  `AGATHA_PROJECT` in the environment, then the `.agatha/repo.toml` of the
  repository you are in (its main checkout for a worktree), then the only
  project on the node. With two, a command run outside a linked repository
  refuses and lists them; it never guesses. So in `~/src/<repo>` of one
  organization, `agatha sync`, `agatha open board` and your agent's tools all
  act on that repository's project, and elsewhere you pass `--project`.
- **Nothing leaks.** The MCP server a hook install registers for a repository
  answers only about that repository's project: an agent working in an Acme
  repository cannot read Globex's tasks, decisions or briefs, and its
  sessions and commits are recorded in Acme's log only. Each log stays in its
  organization's own repository.
- **One repository in both organizations** (a shared library) keeps the
  `repo.toml` of the project it was first linked to. For the other
  organization, work in a clone of its own whose hooks and MCP server are
  pinned with `agatha hooks install --project <project>`, and pass `--project`
  to the commands you run there.

## When something does not match

| What you see | What it means | What to do |
| --- | --- | --- |
| `team join` warns you are not a member | `<admin>` has not added you yet | Step 5, then sync |
| The Sign page refuses your passkey | Your passkey is not registered yet, or you are not on `localhost:7340` | Wait for the signature of `<admin>`, `agatha sync`, retry at `localhost` |
| The page says to run `agatha open` | This browser holds no session, or the link's entry code was used or expired (15 minutes) | `agatha open <page>` once |
| `agatha_task_context` shows the brief as not available | Your node has no key for its initiative yet | Check step 6's order: you sync, `<admin>` syncs, you sync |
| No `agatha_*` tools in Claude Code | The MCP server is not registered for this clone | Step 7, then restart the session |
| A commit without `Agatha-Session` | No session is active, or the git hook is missing | `agatha_start_session`; step 7 |
| `queued … daemon is down` from a tool | `serve` is not running | Start `agatha serve` |
