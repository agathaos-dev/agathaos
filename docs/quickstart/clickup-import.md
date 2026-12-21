# Import ClickUp tasks into a project

For a team admin who wants some ClickUp tasks in Agatha (docs/decisions/0188).
You pick tasks in the web and import them once; after that, a changed title or
description in ClickUp updates the task in Agatha until someone works on it in
Agatha (docs/decisions/0191). New ClickUp tasks never come in on their own. The
only thing Agatha writes to ClickUp is one status change per task, when it is
first worked in Agatha, for the lists where you chose a status (step 2).

## 1. Give the node a ClickUp token

Create a personal token in ClickUp (Settings > Apps > API Token; it starts with
`pk_`). The token sees and does what its ClickUp user can, so use a user who can
read the lists you will import from and, if you choose a status for a list in
step 2, change the status of its tasks.

On your own computer, for one project:

```
agatha clickup token --team <project id>      # paste the token, then Enter
```

It is stored in `~/.agatha/secrets/clickup-<project>.token` with mode 0600. It is
never in the log, the config or a page.

On a hosted server, store the token in a secret file and point
`AGATHA_CLICKUP_TOKEN_FILE` at it (server/README.md). Every project of the server
uses it. On Render: add a Secret File, say `clickup_token`, and set
`AGATHA_CLICKUP_TOKEN_FILE=/etc/secrets/clickup_token`, then redeploy.

## 2. Pick and import

1. Open **Settings > Integrations**. The ClickUp part says a token is configured
   and shows the workspaces it sees. Only people with the dev role in an
   initiative can import; others are told so.
2. Choose the workspace, the space and the list. Lists outside a folder are under
   "Not in a folder".
3. Filter by status, tag or assignee, or include closed tasks. Check the tasks to
   import, or "Select all shown". Subtasks say which task they belong to. Tasks
   already imported are marked and cannot be checked; "Imported, worked in
   Agatha" means ClickUp's edits of it are no longer followed.
4. Choose the initiative they go into. The page remembers it for that list.
   Under **Status in ClickUp once worked in Agatha**, choose one of the list's
   statuses ("in progress", say), or leave "Do not change it". It is saved for
   the list at once.
5. **Import and sign.** Each task becomes a proposal and a draft that accepts it.
   On the Sign page, "Sign these N together" signs them all with one passkey
   prompt. They are then on the Board.

One import holds at most 32 tasks. Import a long list in parts.

## 3. What happens next

Every five minutes `agatha serve` (or the server) asks ClickUp for the tasks of
each list you imported from that changed since the last time: one request per
list when nothing changed. A changed name or description updates the task in
Agatha; the update says it came from ClickUp. Statuses, assignees, comments and
new tasks are not followed.

Once a task is worked in Agatha, ClickUp no longer changes it: a person edited
its title, brief or decisions in Agatha, a session started on it, a PR is linked
to it, or its state is past open (in progress, in review, done, deployed or
cancelled). What was written in Agatha stays; edit the task in Agatha from then
on.

If you chose a status for the list, the next poll moves the task to it in
ClickUp, once. If someone moves it elsewhere in ClickUp later, Agatha leaves it
there. To check now:

```
agatha clickup poll --team <project id>
```

If you discard the drafts of an import, the proposals stay in the Inbox, where a
dev can accept them, or import the same tasks again: Agatha drafts their
acceptance without proposing them twice.

## When something fails

- **"no ClickUp token on this node"**: step 1 was not done on the node serving
  the page.
- **"the ClickUp token was refused"**: the token was revoked or mistyped; store
  it again.
- **429**: over ClickUp's 100 requests a minute. Wait a minute; the next poll
  goes on where it stopped.
- **"status not set"** in `agatha clickup poll`: ClickUp refused the status, for
  example because the token's user cannot edit the task or the status was
  renamed in the list. Fix it in ClickUp or choose the status again; the next
  poll tries again.
