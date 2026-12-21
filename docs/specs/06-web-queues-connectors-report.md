# Spec 06 — web app, queues, Shortcut connector, change report

## Web app (`web/`, React + TypeScript + Vite)

Served at `/` by the node (and later the server). Talks only to the HTTP API.

| View | Content |
| --- | --- |
| Inbox (home) | Items from `/api/t/{team}/inbox/{me}` with sign/confirm actions |
| Board | Tasks by computed state per initiative. No drag to change state; drag only reorders a queue proposal, which then needs confirmation |
| Task | Brief, decisions it implements, open questions, dependencies; timeline: sessions, attempts, deliveries per repo, evidence, decisions, gate results, anchors |
| Decision | Alternatives, chosen option, rationale, implementation, supersession chain, rule and its gate results |
| Initiative | Brief and tasks |
| Progress | Initiatives by completion with start, close and forecast dates, burn-up, velocity, throughput, lead and cycle time, WIP, blocked and stale tasks; drill-down to tasks with what moved each (record 0194) |
| Decisions | Decisions as nodes on a timeline, one lane per initiative, supersessions and shared tasks as edges, merges as ticks; a panel with what came after a decision; a list view |
| History | Events for a file or symbol |
| Settings | Members, roles, keys (passkeys and nodes), trace level, gates |

As built (P15.16, decision ad58d7a6): the main navigation has four areas.
**Inbox** (`/`); **Work**, the Board (`/board`), which opens on the viewer's
next task, with compact cards and the queue, initiatives and creation forms one
click away; **Account** (`/settings`), the person's passkeys and signed-in
devices; and **Team** (`/settings?section=team`), members as one line each with
ids, keys and role changes folded, and folded sections to add a person or a
server and to configure gates, with a link to Organizations on a local node.
Team is shown only to a person who may add people or grant roles in a log, as
core's members view says (`web/src/teamAdmin.ts`). Drafts to sign are reached
from the inbox, History from the anchors that lead to it, and Get started only
until the first run of a local node is finished. The paths are unchanged.

As built (P15.17, decision abb19ccf, which supersedes ad58d7a6 once signed): a
fixed left sidebar, as in Shortcut, replaces the top bar. **Inbox** and
**Work** at the top, **Settings** at the bottom; while a person is in Work or
Settings, their subsections are listed under the link. Work: Next and queue
(`/board?view=queue`), Board (`/board`), Initiatives (`/board?view=initiatives`),
History (`/history`) and Drafts (`/sign`). Settings, each section at
`/settings/<section>`: **My account** (`account`: signed-in devices, profile,
passkeys), **Team** (`team`: members, invitations, adding people, gates, the
link to Organizations), **Connections** (`connections`: agents and MCP,
registered servers with Add a server, trackers, GitHub), **Repos** (`repos`:
linked repositories, the log repository and its sync, the scanner baseline) and
**Appearance** (`appearance`: theme and language, kept in the browser). Team,
Connections and Repos are shown only to a person `isAdmin` holds for; others
see My account and Appearance. Parts the node has no API for are read-only:
what they are and the CLI command that sets them up. `/settings` and
`/settings?section=<section>` redirect to `/settings/<section>`, keeping the
fragment. On screens up to 48rem the sidebar is a bar with a Menu button.

As built (P15.21): Settings is regrouped so each section holds one kind of
action. **Members** (`members`: member cards, each role shown once with its
revocation, granting a role and revoking a member's key folded; your own
passkeys only in My account), **Invitations** (`invitations`: invitation by
email on a hosted team, adding a person by id, the members waiting for a
passkey with their invitation, why a passkey is registered on the person's own
computer folded), **Gates** (`gates`), **Organizations** (`organizations`, a
local node only: the organizations and projects, the founder prefilled from the
signed-in person; Get started uses the same forms) and **Setup** (`setup`:
Connections and Repos merged, read-only said once, each part's commands folded
under "How to set it up"). Drafts waiting about members or newcomers link to
Drafts instead of being listed again. All but My account and Appearance are
shown to admins only. `/settings/team`, `/settings/connections`,
`/settings/repos` and `/organizations` redirect to Members, Setup and
Organizations.

i18n from the start: `en`, `es`, `pt-BR`. Light and dark themes. No state is
computed in the browser beyond display formatting.

As built (phase 4): the Inbox is served at `/`, next to the Sign (`/sign`) and
Register (`/register`) pages of the passkey flow; its actions are person
drafts signed on the Sign page (decision 0054). Component tests run in vitest
with happy-dom and Testing Library (decision 0055).

As built (phase 15, task 4): the Inbox groups the items by what the person has
to do (decisions to sign; task, queue and dependency proposals to confirm;
signals; conflicts; rule violations), each under its count ("3 decisions wait
for your signature"). Inside a group the items keep the node's order (decision
d6d1cea9: severity descending, then oldest first); the page never sorts. An
overview lists every item in one line under its group, linked to its card, so
what waits fits the first screen. Filters by group, project (team) and
initiative are kept per browser (`localStorage`, `agatha.inbox.filter`); while
a filter hides items, the page counts them next to Clear filters and says when
the filter was kept from an earlier visit (record 0166). A
signal opened more than 14 days ago asks whether it is still relevant; it
never closes by itself. The navigation's Inbox link shows the number of open
items of every team on the node, in mostaza, in every view.

As built (phase 15, task 15, record 0165): the groups are by the action the
item needs from the person (sign or choose; answer or confirm; for your
information), across every team, each under its count; the first item that
needs the person is in focus and "for your information" starts folded. A card
says in one line what is asked and who asked, the recommendation and the main
action; the rest (kind, severity, alternatives and their rules, conflict
events, violations, anchors, evidence, short ids, links) is under "Details",
and the overview is gone. Every action first previews what changes and how
many events and passkey prompts it takes; only then the node makes the draft.
Proposed decisions with a recommendation can be batched (keys j, k, o, x) and
drafted together for the Sign page's batch.

As built (Decision view, decision 0058): `/t/{team}/decisions/{id}` shows the
subject, state, scope, proposer, alternatives (recommended, in force), the
history as a supersession chain with links to the steps each one supersedes
and is superseded by, anchors, the rule carried by the proposal and the
results of the gates whose rules name the decision. The actions come from the
node (`actions`, computed by core); signing, rejecting and superseding are
person drafts signed on the Sign page (`/sign?draft=<short>&back=<decision>`).

As built (Task view, decision 0060): `/t/{team}/tasks/{id}` shows the title,
the state computed by core and why it holds (`basis`), one timeline in
canonical order (creation, sessions with their counts and, at their end, the
summary when the node returned it decrypted, attempts, deliveries, evidence,
gate evaluations, dependencies, cancellation; events invalid by authority
struck through), the PRs that count grouped by repository with their state,
the evidence with what it refers to (commit evidence of the task's PRs marked
as such), the gate results on the task and its PRs, the decisions in its scope
linked to their views, and the timeline's anchors. No control moves the state
(Board rule); the only action is `task.cancelled` (and, since decision 0121,
`task.updated`), offered from core's `task_actions` and signed on the Sign
page, which links back to the task.
Inbox items link the tasks they name; the Decision view lists the tasks of its
initiative. Readings: spec question 0012, Agatha decision `sha256:304ed155…`.

As built (signals and conflicts, decision 0062): an inbox signal shows who
raised it; a conflict shows its kind, a sentence on what happened, its events
(type, actor, time and what each says) and the action that resolves it, or a
plain statement that none does yet or that the person cannot sign it.

As built (Settings, decision 0066): `/settings` lists, per team, the node's
person's passkeys (add one in this browser or on another device, revoke one)
and every member with roles (revoke) and keys (passkeys, computers,
encryption keys; revoke), a form to grant a role, an invitation link to
create a member's passkey, and a form to add a person with one role, for
those core says may sign each. A revocation is confirmed inline with what it
does and core's warnings (a person's last passkey; no admin or decider left
with a passkey). Every change is a draft signed on the Sign page, which links
back to Settings. `/invite` creates the invited member's passkey through its
one-use link. A plain note says what works only on this computer today.

As built (record 0179, decision a1be013a): Settings, Invitations has three
parts on a hosted project: Invite a person (with its link to copy), the
invitations (with New link) and Sign-in link for a new device, which also
serves a member with no passkey yet. On a local node or an organization log it
shows the `agatha person add` and `agatha role grant` commands instead. The
forms to add a person and the links to create a member's passkey left the
web; their API routes stay, and `/invite` still serves `agatha key request
--presence`.

As built (Progress, decision record 0194): `/progress`, in Work, lists the
initiatives of one project by completion (done or deployed over tasks not
cancelled, floored), highest first, each with when it started, when it closed
or is expected to close (from the velocity of the last 4 weeks), and the
project's indicators: velocity, work in progress, blocked and stale tasks, lead
and cycle time, tasks done per week. An initiative opens (or a link opens it
with `?initiative=<id>`) onto its burn-up, its indicators and its tasks with
their state, dates and the event that moved each. Numbers come from
`GET /api/t/{team}/progress` (`agatha_core.progress`); the page has no control
that writes, and observers on a hosted server read it.

As built (Decisions map, tasks "Decision graph (2/4)" and "(6/6)", records 0195
and 0200): `/decisions`, next to Progress in the sidebar (marked on the map and on
a decision's page), draws a project's decisions as a vertical graph, as `git log
--graph` draws one: one row per decision, newest first (at `decided_at`, else
`proposed_at`), under a separator per day that counts that day's merges. One rail
per column on the left, named in a staircase above the rails so no name is cut:
one column per area of the code the decisions anchor, in the order core gives
(`areas`), each named as its directory with its count of decisions; initiatives
are a filter and a tag on each row. A graph without areas (an older node) is
drawn by initiative instead: one column per initiative, in the order its first
decision appears, and a "Team (no task)" column first for decisions no task
implements (a decision implemented in several initiatives sits in the first
one's). "Path to the present", on by default, lights the decisions core marks
`on_path` and dims the rest; a selected decision lights what led to it and what
came after it instead (through `builds_on` and `supersedes`), and its panel lists
"What led to it" from `GET /api/t/{team}/decisions/{id}/led-to`, nearest first,
with the files each edge shares, the nearest 8 shown and the rest folded. Each row shows the
decision's short title, its state and its date beside its node; the short title
is the start of the subject (record 0200), and the full subject is the row's
accessible name, its tooltip and the panel's. A node's shape tells its state
(proposed hollow, signed filled, rejected crossed, superseded faded and struck
through); edges run between rails: an arrow from a decision to the one it
superseded, a thin line between two decisions sharing a task, other kinds
dotted. Filters by state, initiative and subject text. Selecting a row (click,
or Enter or Space; arrow keys move up and down the rows and sideways to the
nearest decision of the next column, one Tab stop for the map) opens a panel
beside the graph, sticky from 72rem and under it on a narrower screen: its title
links to the decision's page, then the full subject, state, dates, chosen
alternative, implementing tasks, merges as PR links, the point, and "What came
after" from `GET /api/t/{team}/decisions/{id}/after`, grouped by the decisions
its merges carry, the merges that carry none folded into a count; the graph
marks the point with a row and shades the rows after it. A list view is the
text alternative: the same decisions in the same order in a table, and the
merges newest first. The list takes the whole width until a decision is open;
beside its panel, from 72rem, it leaves out the proposed date, the chosen
alternative and the point, which the panel gives in full, and names each
initiative by its short name; the open decision's row is tinted, framed and
barred as on the map (record 0201). Links name the project, the view and the decision
(`?project=`, `?view=list`, `?decision=<id>`), and a decision's page links back
to the map opened on it. Everything comes from `GET /api/t/{team}/decision-graph`
(`agatha_core.decision_graph`), which the app starts reading with the session,
before the page's code loads; the sidebar's reads for every log wait until it
has answered. Drawn with React, HTML rows and one SVG, no graph library.

As built (Return to a decision, task "Decision graph (4/4)", record 0197): the
map's panel and the Decision view of a signed or superseded decision have a
"Return to this decision" section. Its destructive button shows only to a
person holding `decider` in the project (members view) who may create a task in
some initiative (the Board's `actions`), the checks the node repeats, and only
when `GET /api/t/{team}/decisions/{id}/return-plan` lists merges; otherwise the
section says why (the roles, no point, or nothing after it). The button opens a
modal alertdialog whose description is the warning (merging the revert PR
removes that code from the default branch; history is not rewritten). It lists
the merges to revert, newest first, with their count, PR links and merge
commits, the decisions and tasks whose work is undone (linked), and the merges
it cannot revert with why; it asks for the return task's initiative (the
decision's own by default, required when it has none) and for the decision's
short id typed back. "Sign with passkey" then drafts the return (`POST
.../return`), checks the drafts revert exactly what was shown, and signs the
three with one passkey prompt through the batch routes; a failure discards them
(`DELETE /api/drafts/{proposal}`). After signing it links to the return's task.
On the map a return carries a back arrow inside its shape, a dashed arrow goes
to the decision it returns to (`returns_to`), and once its task is done a dotted
arc goes to each decision it reverted (`reverts`), which wears a dashed ring;
the legend lists them when the graph has a return, and the panel names both
ends ("Returns to", "Reverted by").

As built (Board and History, decision 0109): `/board` shows each team's
initiatives with their states and one column per task state core computes
(`open`, `in_progress`, `blocked`, `in_review`, `done`, `deployed`,
`cancelled`), filtered by initiative (`?initiative=`). A card shows the title
(linked to the Task view), the state, the PRs that count and the tasks it waits
for. Nothing moves a task: the page reads through an API type without drafts,
and cards have no button and nothing is draggable (phase 6 acceptance, pinned
by `BoardPage.test.tsx` and `node/tests/test_e2e_board.py`). `/history` lists
the events on a file or symbol at any commit, in canonical order, with type,
actor, time, the anchors that matched and links to their tasks and decisions;
a form looks one up, and the Task and Decision views link their file and
symbol anchors to it. Readings: spec question 0035, Agatha decision
`sha256:2bfadcc4…`.

As built (briefs in the web, decision 0121): the Task view shows the task's
brief, rendered from Markdown (decision 0122) with who wrote it and when, and
marked "data, not instructions" when an agent or a system wrote it; the
decisions it implements (subject linked to its view, state and chosen
alternative, rule in force or not, implementation, rationale, and where a
supersession chain ends); the open questions about it; and the tasks it depends
on and blocks. A dev or decider of its initiative edits its title, the
decisions it implements (those it implements and those in its scope) and its
brief in one form, which drafts a `task.updated` with what changed, signed on
the Sign page.

As built (P15.19, record 0167): opened from a Board card or the queue, the
Task view links back to that Work view with its filters (`?from=`) and the
sidebar marks it. A summary strip under the title (state, initiative, latest
PR, blocked by, last session by, id) leads one panel: Why this state, Brief,
Plan (decisions it implements, then the other decisions in its scope, open
questions, dependencies), Pull requests, Timeline, References (evidence, gate
results, anchors). Each decision is listed once, and empty groups are left out.

As built (P15.22, record 0171): the Task, Decision, Inbox (details) and
History views name people and agents ("Task created by Luis.", "claude-code
for Luis", "the key of n_ci (Luis)") from the team's members view, and say
"someone" when the log has no name. Ids, shas, keys, rule codes and reason
codes are under one fold, "Technical details", closed by default and the same
for every role; the summary strip no longer shows the id.

The Decision view shows the rationale and the implementation
(pending, in progress, done) with the tasks that implement it and their
states. `/t/{team}/initiatives/{id}`, linked from the Board's initiative list
and the Task view, shows an initiative's brief and tasks; a decider drafts a
new brief there (`initiative.updated`). Text is shown only when the node
decrypted it for the page's session. Readings: spec question 0043 (resolved).

As built (New task and New initiative, decision 0133): the Board offers "New
task" where core says the viewer may create one (a dev of the initiative), and
"New initiative" to a decider of the team; an initiative's page offers "New
task" too. A new task has a title, an initiative, the decisions it implements
(those in the initiative's scope) and a Markdown brief, drafted as one
`task.created`; a new initiative has a title, repositories, a priority and an
optional brief, drafted as `initiative.created` and an `initiative.updated` on
it, signed together in one batch. Both are signed on the Sign page, which
links back. The forms sit outside the columns: cards stay inert.

Since P15.25 (decision record 0174) the Board shows one project at a time,
picked by a selector at the top (remembered per browser, named by `?project=`
in a link), and the creation forms left the Board's toolbar for the Create
page (`/create`), opened by Create at the top of the sidebar for a person who
may create in one of their projects: the project first, then the kind, then
the form.

## Queue proposal algorithm (system event `queue.proposed`)

Deterministic and explainable. For each person:

1. Candidate tasks: `open` tasks of initiatives where the person has role `dev`,
   not assigned in another person's confirmed queue.
2. Remove tasks with unmet confirmed dependencies.
3. Sort by initiative priority, then dependency depth (tasks that unblock more
   go first), then creation order.
4. Keep the person's currently `in_progress` tasks first.
5. `basis` lists the event ids used, so anyone can recompute it.

Code overlap: if two tasks in different people's queues have anchors on the same
files (symbols later, once tasks record them), emit `dependency.proposed` with
`origin: code`. Never reassign.

As built (queues, decision 0116): the algorithm is `queue/1` of SPEC appendix A
("Queues"): in-progress tasks of the person first, then initiative priority
(integers ascending, then labels in code point order), then the number of open
tasks each unblocks through confirmed dependencies, then creation order; tasks
of cancelled initiatives and of another person's confirmed queue are left out.
Core shows it in the State as `queue_orders.<person>`. `basis` is
`{algorithm: "queue/1", events}`, the heads the node computed on: projecting
their causal history gives the order again (`agatha queue verify`). A
confirmation lists exactly the proposal's tasks, reordered. `agatha serve`
proposes its own person's queue after each sync when the order is not that of a
current proposal, and never twice; a new proposal replaces the earlier ones it
saw in the inbox. Readings: spec question 0040, Agatha decision `sha256:b3fc4081…`.

As built (code overlap, decision 0117): by file for now. A task touches the
files of its sessions' step and attempt anchors and of its pull requests'
commits (read from the local clones of the linked repositories). For two tasks
of different people's confirmed queues that share a file, the node of the
person whose task waits (the one less far along, or the newer) proposes it to
wait for the other, with the shared files as anchors; once per pair, never
again after a withdrawal or a dismissal. Readings: spec question 0041,
Agatha decision `sha256:dc3c1afc…`.

As built (Board reorder and inbox actions, decision 0118): the Board's "Your
queue" section shows the viewer's open queue proposal; dragging a task (or its
arrow buttons) reorders it, and "Confirm this order" makes a `queue.confirmed`
draft signed on the Sign page, which links back to the Board. Without a
proposal it shows the confirmed queue. Task cards still have no buttons and are
not draggable: nothing moves a task between columns. In the inbox, a queue
proposal is reordered and confirmed or dismissed, a dependency proposal
confirmed or dismissed, a task proposal accepted or dismissed
(`proposal.dismissed`), as core's `proposal_actions` allows. The dependency
proposals of one initiative and one proposer are one item, confirmed or
dismissed all at once or as picked, with lists of proposals
(`web/src/dependencyLists.ts`, decision e0e7a851).

## Shortcut connector (`integrations/shortcut`)

Mapping: Epic → initiative; Story → task, named by a `tracker` anchor
`{kind: tracker, system: shortcut, type: story, id}` (decision 0107).

| Direction | What |
| --- | --- |
| Shortcut → Agatha | A new story in a mapped epic enters as a `task.proposed` (actor `system`, source `shortcut`) with the story's `tracker` anchor and the story description as its brief (`task.brief` content); a person with `dev` accepts it with `task.created` naming the proposal. After acceptance, a changed title or description gives a `task.updated` (actor `system`) anchored to the same story, with the new title in `changes` and the new description as its brief. A connector never changes `implements`, and never updates a task it did not propose (SPEC section 9, "Tasks"). Epic descriptions are not imported: `initiative.updated` is person-only |
| Agatha → Shortcut | Computed task state written to a custom field or label (`agatha:in_review`, `agatha:done`); link to the Agatha task view |

A proposal's brief is not refreshed before acceptance: a story edited while its
proposal waits gives its `task.updated` once a person accepts the proposal.

Shortcut workflow states stay owned by the team; Agatha does not move them unless
the team enables "follow computed state". Polling with the REST API in the node;
webhooks in the hosted server. Verify API details against current Shortcut docs and
record fixtures.

As built (decision 0123):

- `integrations/shortcut` (MIT) is the REST client and the label rules;
  `agatha_node.shortcut` maps, imports and labels, from core's projection.
- A person runs `agatha shortcut map --epic E --initiative I` (node config) and
  `agatha shortcut token` (a 0600 file under `secrets/`, never in the log, the
  config or the repository). `agatha serve` polls with ingestion, every five
  minutes; `agatha shortcut poll` polls once.
- Stories come from `POST /api/v3/stories/search` per epic, from that epic's
  cursor. A story no proposal names enters with the anchor's `url` set to its
  `app_url`, its name as title and its description, redacted, as the brief. A
  story is never proposed twice, whatever local state is lost.
- After acceptance, an update is made when the story differs from the
  connector's own last import into that task, so a person's brief is not
  replaced until the story changes.
- Labels: `agatha:proposed`, `agatha:dismissed` or `agatha:<task state>`,
  written when the state changes, with the story's other labels sent back as
  they are and the answer checked. Only the label is written: the link to the
  task view waits for Agatha decision `sha256:276437cf…`.
- At most 100 requests per poll; a 429 ends the poll and the next one goes on.
- The test fixtures are synthetic until `agatha shortcut record` replaces them
  with a recording of a real workspace; `--probe-labels` settles whether `PUT
  labels` replaces or adds.

Picked in the web (decision 0192, as the ClickUp connector below):

- **Settings > Integrations > Shortcut**, beside ClickUp, for a person with `dev`
  in an initiative (`agatha_node.shortcut_picker`). The token is the connector's:
  `secrets/shortcut-<team>.token`, else `secrets/shortcut.token`, which a hosted
  server copies from `AGATHA_SHORTCUT_TOKEN_FILE`; no route answers with it. The
  page learns whether one is configured and its workspace's name.
- The person lists a team's (Shortcut group's), an epic's or an iteration's
  stories (`POST /api/v3/stories/search`, 50 a page) or searches them
  (`GET /api/v3/search/stories`, 25 a page, Shortcut's `next` token), filters by
  workflow state, label, owner and "include done" (archived stories never show),
  checks stories (at most 32, `BATCH_MAX`) and chooses the initiative, remembered
  per team, epic or iteration.
- An import proposes each story (system, source `shortcut`, the same anchor) and
  drafts the person's `task.created`, signed together on the Sign page. A story a
  proposal names is refused (409), but for one only open proposals name with no
  draft of the person accepting it (discarded drafts, or a mapped epic's proposal
  waiting in the Inbox): its acceptance is drafted instead.
- The poll runs for a team with a token and a mapped epic or an accepted story
  the connector proposed. An accepted story outside every mapped epic is followed
  by one `POST /api/v3/stories/search {updated_at_start}` a poll; its edits give
  `task.updated` as above, and it gets the same `agatha:<state>` label. A task
  worked in Agatha (record 0191's rule, picked or epic-mapped) is no longer
  updated from Shortcut; the picker marks it worked. New
  stories never come in from the picker's path. The epic mapping stays (Agatha
  decision `sha256:d92ed024…`, proposed, recommends keeping both).

## ClickUp connector (`integrations/clickup`)

Selection: a person picks ClickUp tasks in the web and imports them once; each
becomes a task named by a `tracker` anchor `{kind: tracker, system: clickup,
type: task, id}` (decision 0107; `system` is free text in the catalog). New
ClickUp tasks never enter on their own (decision 0188).

| Direction | What |
| --- | --- |
| ClickUp → Agatha | Settings > Integrations > ClickUp: browse Workspace > Space > Folder > List (folderless lists included), filter a list's tasks by status, tag, assignee and "include closed", check tasks (subtasks show their parent), choose the project and initiative. The import gives, per task, a `task.proposed` (actor `system`, source `clickup`) with the anchor and the markdown description, redacted, as its brief, and the person's `task.created` draft accepting it; the person signs the drafts in one batch. After that, a changed name or description gives a `task.updated` (actor `system`) anchored to the same task, until the task is worked in Agatha (a person's `task.updated`, a session, a PR or a state past open; decision record 0191). A connector never changes `implements`, and never updates a task it did not propose (SPEC section 9, "Tasks") |
| Agatha → ClickUp | Once a task is worked in Agatha, its ClickUp task is set, once, to the status a dev chose for its list in Settings > Integrations (none by default): `PUT /v2/task/{id}` with `status` (decision record 0191). Nothing else; after that, ClickUp statuses stay the team's |

As built (decision 0188):

- `integrations/clickup` (MIT) is the API v2 client; `agatha_node.clickup`
  browses, imports and follows edits, from core's projection.
- The token is a 0600 file (`agatha clickup token`, or a hosted server's
  `AGATHA_CLICKUP_TOKEN_FILE`), never in the log, a page or a log line.
- Routes, for a person with `dev` in some initiative: `GET /api/t/{team}/clickup`
  (configured, workspaces, initiatives the person may import into),
  `.../clickup/workspaces/{id}`, `.../clickup/spaces/{id}`, `.../clickup/lists/{id}`,
  `.../clickup/lists/{id}/tasks` and `POST .../clickup/import`.
- At most 32 tasks an import, one passkey prompt. A task a proposal names is
  refused, but for an open proposal no draft accepts: its acceptance is drafted.
- Updates: each newly accepted task read once, then one listing per list with
  `date_updated_gt`, every five minutes with ingestion; at most 40 requests a
  poll, a 429 ends it. A task worked in Agatha is left out (record 0191), and the
  picker's rows say `worked`.
- Status write: `PUT /api/t/{team}/clickup/lists/{id}/working {status}` keeps a
  status of the list (checked against `GET /v2/list/{id}`) on the node; the poll
  then sets each newly worked task of that list to it, once, retrying a 429 or a
  refusal at the next poll.
- The test fixtures are synthetic until `agatha clickup record` replaces them.

## Change-management report

`agatha report changes --from DATE --to DATE [--repo R] [--format md|json|pdf]`

For every merged change in the period: PR, commits, task, initiative, agent tools
and people involved, sessions, evidence (tests, CI, analysis), gates and results,
decisions in force on touched anchors, approver (person who signed or confirmed).

Formats: Markdown, JSON (stable schema in `docs/specs/report.schema.json`) and
PDF. Summary section answers the common questionnaire items: how changes are
reviewed, how AI-generated changes are controlled, who approves, and where
evidence is kept.

Tests: a fixture log with ten changes produces a byte-stable JSON report.

As built (decisions 0125 and 0126):

- **What a change is.** A change is a PR whose first `pr_merged` falls in the
  window. Its time is `merged_at`, the forge's merge time (SPEC section 6),
  else the clock of its observation. The report projects the whole log, so
  evidence and close-gate results recorded after a merge count.
- **Per change**, the document gives:
  - its commits as merged and the sessions their trailers name;
  - the files its merge commit changed, as its `pr_merged` recorded them at
    ingestion (`files_state`: `recorded`, `truncated` or `not_recorded`);
  - its tasks with their initiative and who created or proposed them;
  - the sessions of those tasks and commits, with agent tools and people;
  - its evidence: on its commits, naming its PR, or recorded on its tasks
    alone;
  - the latest result of each gate on the PR or its tasks;
  - the decisions in force when it merged, with why each is listed
    (`implements`, `anchor` or `gate`);
  - its approvals: approving forge reviews, the creation of each task, and
    signatures on the decisions a task implements.
- **Summary.** `facts` counts the changes; `answers` gives one paragraph for
  each questionnaire item.
- **Formats.** Markdown has a summary, then one table per change. The PDF
  (fpdf2) has the same sections with an outline.
- **Pinned by** `core/tests/fixtures/report_changes.json`, byte for byte.

Readings: spec question 0045 (resolved).

As built (supersession chain, decision 0064): the Decision view lists the
chain of decisions that replaced one another (from core), each linked to its
view, with its state and choice and the one in force marked, and says when a
decision stays in force until its replacement is signed or which decisions a
proposal replaces once signed. A supersession step links the new decision.
Superseding is a form for a new decision (subject and alternatives prefilled
from the current one) or a button per decision already proposed in the same
scope; the Sign page shows the proposal's alternatives and anchors and the
decision a supersession names, and leads to the new decision.

As built (rules and gates, decisions 0088 and 0089):

- **Decision view.** It shows:
  - the rule's version (the proposal's id) and whether it is in force;
  - each gate that lists it, with its point, `strict`, trusted evaluators
    (key, node, person; revoked ones marked) and latest result per target;
  - the gate's last 10 evaluations, latest first, each with its target,
    commit, signing key, whether the gate trusts that key, and the violations
    of this rule (the others counted);
  - the gate's disputes.
- **Task view.** It shows the evaluation behind each gate result, the
  disputes on the task and its PRs, and each timeline evaluation's violations.
- **Violations.** They show what they found and their anchors. A `file`
  anchor on `github.com` links to its line at the evaluated commit; other
  anchors are text.
- **Disputes.** A dispute lists its evaluations and what closes it: a later
  evaluation of the same gate and target, signed after them by one of the
  gate's trusted evaluators, or nothing when the gate lists none. In the
  inbox, a dispute shows who signed each evaluation; a rule violation lists
  its violations and the rules they break.
- **Settings → Gates.** It lists the gates, with their rule versions (in force
  or not), evaluators and results. An admin configures a gate:
  - the point;
  - rule versions among the rules in force;
  - `strict`;
  - evaluators among the registered node keys.

  A strict gate without evaluators cannot be submitted. The configuration is
  a draft signed on the Sign page. "Replace this gate" starts from an existing
  gate and drafts a `gate.configured` with `replaces`: once signed, the
  earlier gate counts at no point, and the page shows it as replaced
  (decision 0098).

Readings: spec question 0025 (resolved).
