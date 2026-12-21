# Import Shortcut stories into a project

For a team admin who wants some Shortcut stories in Agatha (docs/decisions/0192).
You pick stories in the web and import them once; after that, a changed title or
description in Shortcut updates the task in Agatha, and the story gets an
`agatha:<state>` label with the task's state. New stories never come in from the
picker on their own. (Mapping a whole epic with `agatha shortcut map` still works:
every new story of that epic is proposed, decision 0123.)

## 1. Give the node a Shortcut token

Create an API token in Shortcut (Settings > Your Account > API Tokens). A token
belongs to one workspace and sees what its user sees. Agatha writes only the
`agatha:` label on the stories it imported, so the user must be able to edit
those stories.

On your own computer, for one project:

```
agatha shortcut token --team <project id>      # paste the token, then Enter
```

It is stored in `~/.agatha/secrets/shortcut-<project>.token` with mode 0600. It is
never in the log, the config or a page.

On a hosted server, store the token in a secret file and point
`AGATHA_SHORTCUT_TOKEN_FILE` at it (server/README.md). Every project of the server
uses it. On Render: add a Secret File, say `shortcut_token`, and set
`AGATHA_SHORTCUT_TOKEN_FILE=/etc/secrets/shortcut_token`, then redeploy.

## 2. Pick and import

1. Open **Settings > Integrations**. The Shortcut part, under ClickUp, names the
   token's workspace. Only people with the dev role in an initiative can import;
   others are told so.
2. Under "Stories from", choose a team, an epic or an iteration, or search.
3. Filter by state, label or owner, or include done stories. Check the stories to
   import, or "Select all shown". Stories already imported are marked and cannot
   be checked; a story proposed but not signed yet can be.
4. Choose the initiative they go into. The page remembers it for that team, epic
   or iteration.
5. **Import and sign.** Each story becomes a proposal and a draft that accepts it.
   On the Sign page, "Sign these N together" signs them all with one passkey
   prompt. They are then on the Board.

One import holds at most 32 stories. Import a long list in parts.

## 3. What happens next

Every five minutes `agatha serve` (or the server) asks Shortcut for the stories
updated since the last time: one request when nothing changed. A changed name or
description updates the task in Agatha; the update says it came from Shortcut.
Once the task is worked in Agatha (a person edits it, a session starts on it, a PR
names it, or it moves past open), Shortcut edits no longer reach it, and the picker
shows it as "Imported, worked in Agatha". The story's `agatha:` label follows the
task's state. Workflow states, owners,
comments and new stories are not followed. To check now:

```
agatha shortcut poll --team <project id>
```

If you discard the drafts of an import, the proposals stay in the Inbox, where a
dev can accept them, or import the same stories again: Agatha drafts their
acceptance without proposing them twice. The same holds for a story a mapped epic
proposed.

## When something fails

- **"no Shortcut token on this node"**: step 1 was not done on the node serving
  the page.
- **"the Shortcut token was refused"**: the token was revoked or mistyped; store
  it again.
- **429**: over Shortcut's 200 requests a minute. Wait a minute; the next poll
  goes on where it stopped.
