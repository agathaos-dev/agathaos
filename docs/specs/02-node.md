# Spec 02 — node

Package `agatha_node`, distribution `agathaos` (the name `agatha` is taken on
PyPI). Installed with `uv tool install agathaos`. One binary entry point:
`agatha`.

## Local layout

```
~/.agatha/
  config.toml            # node id, teams ([orgs.<org>.teams.<team>] for an organization's), log remotes, API token
  keys/<node>.ed25519    # node key (0600)
  keys/<node>.x25519     # encryption key: opens scope keys wrapped for this node (0600)
  keys/<org>/<node>.*    # the node and encryption keys of one organization's projects (spec 08, decision 0145)
  secrets/shortcut-<team>.token  # the team's Shortcut API token (0600, decision 0123)
  teams/<team>/
    log/                 # clone of the team log repo (events/...)
    agatha.db            # SQLite store + projection
    content/             # separable content: scopes/<key_scope>/{blobs,wraps}/ (the `content` branch)
    shortcut.json        # Shortcut connector bookkeeping: epic cursors, labels written
<repo>/.agatha/
  repo.toml              # team id, its organization, repo slug, tracker mapping
  agents/<key>.json      # one agent's session (Claude Code session id as key; decision 0052)
  current-session        # session of callers without an agent key, read by the trailer hook
  outbox/                # events queued while the daemon is down
```

## CLI

Every command that acts on one project takes `--project P` (alias of `--team`)
and otherwise resolves it as spec 08 says, first match wins: `AGATHA_PROJECT`,
the `.agatha/repo.toml` of the working directory's repository (its main
checkout's for a worktree), the only project on the node; else it refuses and
lists the projects. `agatha mcp` and the hooks resolve per call, from the
repository they run in (`agatha_node.projects`, decision 0145).

| Command | Does |
| --- | --- |
| `agatha init [--key-file FILE\|-]` | Create node key and config; `--key-file` recreates a node from its kept key (the CI's) |
| `agatha team create --name N --log-remote URL` | Creates `team.created` (needs passkey: opens the local web flow) and the log repo layout |
| `agatha team join --log-remote URL --person P [--organization ORG]` | Clones the log; warns when P is not a member, holds no role or has no passkey; prints the next steps (decision 0129). A project of an organization (`--organization`, or the one its log names) uses that organization's keys (decision 0145) |
| `agatha org create --name N --log-remote URL --person P [--org ORG] [--passkey KEY] [--adopt-keys]` | Drafts `organization.created` like `team create`; `--passkey` signs with a passkey of this node, `--adopt-keys` gives the organization this node's current keys (decision 0147) |
| `agatha org import --from TEAM [--org ORG]` | Drafts `person.added` and presence keys of the team's persons into the organization log, each signed alone (decision 0147) |
| `agatha org replicate --person P [--project X]… [--org ORG]` | Drafts the replicas that bring P up to date in the organization's projects on this node (decision 0146) |
| `agatha project create --name N --repo R… (--log-remote URL \| --team T) [--org ORG]` | Drafts `project.created` (organization admin) and a new project log's `team.created`, or `team.organization_set` of an existing team log (decision 0147) |
| `agatha team organization --set ORG --project-event ID` | Drafts `team.organization_set` (admin): links an existing team log to its organization (spec 08, "Migration") |
| `agatha team upgrade` | Puts a team into the organization its log names: config, its key files under `keys/<org>/` (the same keys, still registered), `organization` in its repositories' `repo.toml` (decision 0145) |
| `agatha key request --presence [--new]` | Creates the person's passkey on this node and prints the request token and fingerprint an admin registers it from (decision 0129) |
| `agatha key register --presence --person P --request TOKEN` | An admin drafts `key.registered` of P's requested passkey; prints its fingerprint (decision 0129) |
| `agatha key register --node` | Opens the web flow to sign `key.registered` for this node with the person's passkey (`--node --encryption`: both keys) |
| `agatha key register --node --for-node NODE --public-key B64URL` | Opens the web flow to sign `key.registered` for another node's key held by the person (the CI's; decision 0087) |
| `agatha key register --encryption` | Creates this node's X25519 key and opens the web flow to sign its `key.registered` (class `encryption`) |
| `agatha key revoke --key K [--project X]` | Drafts `key.revoked` of key K, refused as the Settings page refuses it: an unknown or revoked key, a repeat of a waiting draft, a key this node's person may not revoke |
| `agatha repo link` | Writes `.agatha/repo.toml` for the current repo; a repository belongs to one project of an organization (decision 0145) |
| `agatha serve` | Daemon: HTTP API + web app on `127.0.0.1:7340` |
| `agatha sync` | Pull log, import new events, push local events |
| `agatha ingest git [--since]` | Read commits/PRs/merges from the repo and the forge API; emit `delivery.observed` |
| `agatha ingest ci` | Read CI runs; emit `evidence.recorded(kind=ci)` |
| `agatha ingest sarif --file F --repo R --commit SHA [--run ID] [--task T] [--baseline FILE]` | Normalize a SARIF log with `agatha-scan sarif`; emit `evidence.recorded(kind=analysis)`; raw SARIF to separable content |
| `agatha shortcut token\|map --epic E --initiative I\|unmap --epic E\|poll\|record --epic E -o FILE [--probe-labels S]` | Shortcut connector: the API token (stdin, 0600 file), the epic → initiative mapping, one poll (`serve` polls with ingestion), a recorded test fixture (decision 0123) |
| `agatha rule define --rule JSON [--scope S]` / `rule retire VERSION` / `gate configure --point P [--rule V...] [--strict] [--evaluator K...] [--replaces GATE]` | Drafts `rule.defined` / `rule.retired` / `gate.configured` for an admin's passkey (decisions 0087 and 0098); `--rule` may be left out only with `--replaces` |
| `agatha gate eval --gate G (--pr N \| --task T) [--base REV] [--head REV] [--setup CMD]` | Evaluate a gate (scanner in temporary worktrees, evidence rules by core); emit `gate.evaluated` with `base` (merge gates only) and the `evidence` read, and the signals of open disputes (decisions 0084, 0085, 0100) |
| `agatha gate reverify (--evaluation E \| --gate G --pr N)` | Re-run a stored evaluation on its history, against its `base` and reading its `evidence`; emit it only when it disputes it (decisions 0086, 0102) |
| `agatha session start --task T [--trace-level N]` / `end [--session ID] [--summary TEXT \| --summary-file PATH]` | Session events and the agent's (or checkout's) current session, at the trace level in force for the task unless `--trace-level` is given (decision 0127); `--session` ends any started session of yours by id; the summary is redacted and encrypted into separable content |
| `agatha trace set --level 1\|2\|3 [--scope team\|INITIATIVE]` | Drafts `trace_level.changed` for the passkey of an admin or decider of the scope (decision 0128) |
| `agatha open [PAGE]` | Prints a one-use URL of a web page: `inbox` (default), `board`, `history`, `sign`, `settings`, or a task, decision or initiative by id or prefix (decision 0128) |
| `agatha content status` | Scope keys, blobs and wrap records on this node; readable or suppressed |
| `agatha hooks install --tool claude-code|codex|git` | Install agent hooks and git hooks |
| `agatha mcp` | MCP server over stdio |
| `agatha state [--at EVENT]` | Print computed state |
| `agatha verify` | Rebuild projection from the log and compare with stored projection |
| `agatha task create (--initiative I --title T \| --from-proposal P) [--brief-file F] [--implements D[,D...] ...]` | Drafts `task.created`; the brief (Markdown, `-` reads stdin) is sealed into its separable content (decision 0108) |
| `agatha task update TASK [--title T] [--implements D[,D...] ... \| --clear-implements] [--brief-file F]` | Drafts `task.updated` with `changes {title?, implements?}` and the brief as content (decision 0107) |
| `agatha initiative update INITIATIVE --brief-file F` | Drafts `initiative.updated` with `changes {}` and the initiative's brief as content; INITIATIVE may be an unsigned `initiative.created` draft (decision 0133) |
| `agatha decision supersede ORIGINAL (--by DECISION \| --subject S --alternative A ... [--recommended N])` | Drafts the supersession of a decision in force by a decision already proposed, or by a new proposal of the person drafted first (decision 0064) |
| `agatha queue show [--person P]` / `propose` / `verify PROPOSAL` | A person's computed order (`queue/1`), current proposals and confirmed queue; propose this node's person's queue if due; recompute a proposal from its `basis` (exit 1 when it does not reproduce) (decision 0116) |
| `agatha queue confirm PROPOSAL [--order T1,T2,...]` / `queue dismiss PROPOSAL` | Drafts `queue.confirmed` (the proposal's tasks, reordered) or `proposal.dismissed` (decision 0118) |
| `agatha dependency confirm\|dismiss [DEPENDENCY ...] [--initiative I \| --all] [--proposed-by WHO]` / `dependency withdraw DEPENDENCY` / `dependency overlaps` | Drafts `dependency.confirmed` or `proposal.dismissed` on the dependencies named, the open ones of an initiative or every open one the person may act on (optionally of one agent tool, person or node): one draft per initiative and per 256 of its dependencies, listed in `proposals`, all signed with one passkey prompt up to 32 drafts (decision e0e7a851); `dependency.withdrawn`; proposes this node's person's code-overlap dependencies now (decisions 0117, 0118) |
| `agatha metrics [--from DATE] [--to DATE] [--format md\|json] [--utc-offset=±HH:MM] [--notes FILE]` | Dogfood metrics per day and in total, read-only (decision 0057) |
| `agatha report changes --from DATE --to DATE [--repo R] [--format md\|json\|pdf] [--utc-offset=±HH:MM] [--output FILE]` | Change-management report of the PRs merged in a period, read-only (decisions 0125, 0126) |
| `agatha baseline graph [--repo PATH] [--commit REV] [--out FILE] [--setup CMD] [--bin-dir DIR] [--json]` | A repository's dependency summary from `agatha-scan index` and `graph`: modules, candidate layers, heaviest dependencies, cycles, external packages; JSON and Markdown, read-only (decision 0136) |

## HTTP API (localhost)

Reads need no token from localhost; writes need `Authorization: Bearer <node token>`.
All paths below are relative to `/api/t/{team}` (for example `/api/t/{team}/state`),
so the same API works for several teams and in the hosted server.

| Method | Path | Returns / does |
| --- | --- | --- |
| GET | `/state` | Summary: initiatives, tasks by state, conflicts, signals |
| GET | `/tasks/{id}` | Task with sessions, attempts, deliveries, evidence, decisions, anchors; its brief, the decisions it implements, open questions and dependencies (decision 0121) |
| GET | `/initiatives/{id}` | Initiative with its brief, its tasks and what the node's person may sign on it (decision 0121) |
| GET | `/queue/{person}` | Confirmed queue and pending proposal |
| GET | `/inbox/{person}` | Pending items for that person: decisions, confirmations, conflicts, signals |
| GET | `/decisions/{id}` | Decision with alternatives, history, supersession chain; its rationale and the tasks that implement it (decision 0121) |
| GET | `/history?anchor=` | Events touching a file or symbol anchor, with the tasks and decisions they belong to (decision 0109) |
| GET | `/board` | Initiatives in creation order with their state and tasks: title, state, PRs, `blocked_by` (decision 0109) |
| GET | `/gates` | Gates with their rules, latest result per target and disputes (decision 0087) |
| GET | `/gates/{id}` | One gate, plus its valid evaluations (signer key, trusted) and those rejected by authority |
| POST | `/events` | Submit a fully signed event (used by the web app for person events) |
| POST | `/agent/events` | Submit an unsigned agent/system draft; the node signs with its key after checking the type is agent-allowed |
| POST | `/webauthn/register/options`, `/verify` | Passkey registration |
| POST | `/webauthn/sign/options` | Returns the challenge for a given unsigned person event (challenge = SHA-256(M)) |
| POST | `/webauthn/sign/batch/options` | Checks a batch of drafts and returns its challenge, SHA-256(M_B) of the sorted ids (decision 0113) |
| POST | `/drafts/batch/signature` | Stores a batch of drafts signed with one assertion, in signing order, up to the first invalid one (decision 0113) |

## Sync over git

A round holds the clone's lock (`log.lock` next to it): one process at a time
writes the clone (decision 0158).

0. Recover a cut round: commit event files left staged or untracked that the
   node verifies (named after their id, bytes of a valid stored event); stop,
   naming the files, on any other change in the clone. Nothing is reverted.
1. `git pull --rebase` on the log clone (no conflicts are possible on `events/`).
   One `git ls-remote` reads the remote first; when it has the clone's HEAD and the
   store has not changed since a round ended at that HEAD, the round stops there
   (docs/decisions/0186).
2. Import every new file: verify file name equals id, run structural check, store.
3. Write local events not yet in the clone as files; commit them (only them) with message
   `agatha: N events from <node>`; push. On rejection, repeat from 1.
4. Re-run projection incrementally.
5. Content round (decisions 0047, 0048): fetch the history-free `content`
   branch, merge it with `teams/<team>/content/` (drop suppressed scopes and
   records that do not verify), wrap keys for new readers, push a parentless
   commit with `--force-with-lease`; once per suppression, expire reflogs and
   gc the clone.

Run on `agatha serve` every 60 seconds and on demand.

## Ingestion

- **git**: walk new commits in linked repos; parse `Agatha-Session` trailers.
- **forge (GitHub first)**: PRs opened, merged or closed without merge via REST
  API with a token from env or `gh auth token`; poll with ETags. Webhooks belong
  to the hosted server.
- **CI**: GitHub Actions runs for linked repos, with the run's workflow in
  `workflow`, emitted oldest first so that the latest evidence of a workflow
  is its latest run (decision 0103).
- **deployments**: GitHub Deployments API, or an explicit
  `agatha ingest deploy --repo R --commit SHA --env prod` called from the deploy job.
- **analyses**: `agatha ingest sarif` for a SARIF file a CI job or a person
  produced (spec 05, "SARIF ingestion"; decisions 0083 and 0105): the raw
  SARIF, or a trimmed one when it does not fit, in the initiative of the task
  or of the commit's PRs' tasks. `serve` does not fetch SARIF artifacts from CI
  yet.

All ingestion is idempotent: the node keeps a cursor per source and checks for an
existing event with the same `(kind, repo, ref)` before emitting.

## Tests

- CLI end-to-end with a temporary log remote (bare git repo on disk).
- Two nodes syncing concurrently produce the same state.
- Ingestion against recorded GitHub API fixtures (no live calls in tests).

## As built (phase 2)

Modules of `agatha_node`: `config` (home, config, node key), `tomlw`, `emit`
(signs agent/system events only), `gitcmd`, `sync` (log clone and sync),
`team` (`TeamNode`, `join`, key draft), `repos` (repo slugs, `repo.toml`),
`github` (REST client), `ingest`, `verify`, `api` (FastAPI app), `serve`, `cli`.

- **CLI exit codes:** 0 ok, 1 a check, sync or ingestion failed, 2 usage or
  configuration error, 3 needs a passkey in the web flow (phase 4).
  `team create` exits 3. `key register --node` prints the unsigned
  `key.registered` draft (with `data.node`, so the key signs this node's system
  events and its person's agent events) and exits 3; it exits 0 once the key is
  registered. `agatha session start|end`, `hooks install` and `mcp` are phase 3;
  `report` is phase 6.
- **Sync** (decision 0031): branch `main`; files whose name is not their
  event id are reported and not imported; only valid events are pushed (pending
  events wait until valid, invalid ones stay local). Imported paths are kept in
  the node table `node_log_files`.
- **Ingestion** (decision 0033): `agatha ingest git [--path P] [--since D]
  [--no-forge]` walks local branches and remotes for `Agatha-Session` trailers
  and reads PRs and their commits from GitHub (API version 2022-11-28, decision
  0032; token from `GITHUB_TOKEN` or `gh auth token`; ETags; `Link` pagination);
  `agatha ingest ci` records completed Actions runs; `agatha ingest deploy --repo
  R --commit SHA --env E [--path P]`. The GitHub Deployments API is not read
  yet. Node tables: `node_cursors` (cursors and ETags), `node_deferred` (commits
  whose session is not known yet).
- **HTTP API:** `GET /api` (node, version, teams); under `/api/t/{team}`:
  `GET /state` (summary: initiatives, task ids by state, conflicts, open
  signals, invalid-by-authority), `GET /tasks/{id}` (task, its sessions,
  evidence and gate results), `GET /decisions/{id}`, `GET /queue/{person}`
  (confirmed queue and unconfirmed proposals), `GET /history?anchor=<JSON>`
  (valid events with an anchor or ref containing those fields). `POST /events`
  answers 201 valid, 202 pending, 422 invalid (stored anyway), 200 duplicate.
  `POST /agent/events` takes `{type, actor: {kind: agent, tool, role?} |
  {kind: system, source}, data, content?}`, fills person and node, and answers
  403 for person actors, person-only types or another person or node.
  `GET /inbox/{person}` and the `webauthn/*` endpoints answer 501 until phase 4.
  Reads from a non-loopback client need the token too.
- **verify:** every log file named after its id and imported; a fresh store
  fed with the stored rows in arrival order gives the same statuses; the rebuilt
  projection equals the projection tables byte for byte (`--repair` rewrites them).

## As built (dogfood Block A)

Brought forward from phase 4 (decisions 0035–0037); supersedes the phase 2
notes on exit code 3 and the 501 passkey endpoints. New modules: `drafts`,
`access`, `webauthn`, `passkeys`.

- **Layout.** `teams/<team>/drafts/<hex>.json` (person drafts),
  `pending/<team>.json` (team creations), `web-codes/` (SHA-256 of one-use
  codes); `config.toml` gains `[credentials.<credential id>]` with `key`,
  `person`, `public_key`, and for a passkey registered through this node its
  `name` (given at registration, at most 64 characters) and `rp_id`
  (docs/decisions/0152).
- **Drafts.** The node builds the full body of a person event: `parents` = store
  heads not covered by the drafts it needs + those drafts (docs/decisions/0190);
  `clock` per spec section 8 with this node as `clock.node`; `data` checked with
  core's models. A draft needs an earlier unsigned draft of its person when it
  names it in its data, when either is an access change (`person.*`, `role.*`,
  `key.*`, `team.*`, `organization.*`, `project.*`), or when both change existing
  entities and name one in common. A draft whose parent is unsigned answers 409
  ("sign or discard draft X first: this draft needs it"); the others are signed
  in any order, with the words they were made with. Discarding one drops the
  drafts that name it and rebuilds the later ones that had it in their history
  (renaming rebuilt ids in their data); the others keep their ids. A file lock in the drafts
  folder serializes the CLI and `serve`. Drafts never enter the store or the log.
- **CLI.** Exit codes are 0, 1 and 2; 3 is no longer returned. `team create
  --name --log-remote --person [--team] [--origin]` checks that the remote is
  reachable and has no `main`, saves the team creation and prints the
  `/register` URL. `key register --node`, `initiative create --title --repo
  --priority`, `task create --initiative --title | --from-proposal`, `decision
  sign <proposal> --choice`, `decision reject <proposal>`, `person add --person --name` (in a project log or
  an organization log, refused as the Settings page refuses it) and `role grant
  --role [--person] [--scope]` make drafts; `sign` lists them. Each prints
  `draft <short id>  <type>  <summary>`, `  words: <four words>` (the words the
  page shows, docs/decisions/0169) and `http://localhost:<port>/sign#c=<code>`,
  warns when `serve` does not answer or has no web app, and opens the browser
  in a terminal (`--open/--no-open`). Ids take a unique hex prefix (4+ digits).
  `--from-proposal` records `data.proposal` (not read by the projection yet).
- **HTTP API.** `POST /api/web/session {code}` → a local account session of the
  node's person in an HttpOnly cookie (one-use entry code, 15 minutes; the
  session lasts 30 days from its last use and survives a restart, decision
  ec1fecee, record 0160). With the session or the API token:
  `GET /api/drafts` (each draft with the `origins` a page may sign it at,
  decision 0153), `DELETE /api/drafts/{id}`, `POST
  /api/webauthn/register/options {team}`, `POST /api/webauthn/register/verify
  {team, credential_id, client, authenticator, public_key}`, `POST
  /api/webauthn/sign/options {draft}` (challenge = SHA-256(M) of the draft id,
  `allowCredentials` = the person's registered presence keys on this node,
  UV required), `POST /api/drafts/{id}/signature {credential_id, client,
  authenticator, signature}` (201 valid, 202 pending, 422 invalid and stored,
  409 out of order). The same register and sign-options routes exist under
  `/api/t/{team}/webauthn/...`; registering for an existing team drafts a
  presence `key.registered`. Batches (decision 0113): `POST
  /api/t/{team}/webauthn/sign/batch/options {drafts}` returns `{drafts, batch,
  publicKey}` with challenge SHA-256(M_B) of the sorted ids, and `POST
  /api/t/{team}/drafts/batch/signature {drafts, credential_id, client,
  authenticator, signature}` stores the events in signing order up to the first
  invalid one and returns a result per draft (`valid`, `pending`, `invalid`,
  `not_submitted`; 201, 202 or 422 for the worst). A batch is the first 2 to 32
  drafts of the team, of the node's person, none of a type a batch never signs
  (422 for the count or the type, 404 for unknown or other teams' drafts, 403
  for another person's, 409 for a gap). The session token reaches nothing else (`POST
  /events` and `/agent/events` still need the API token). `GET /api` adds
  `web`. `GET /inbox/{person}` still answers 501 (until phase 4, below).
- **Team founding.** A signed `team.created` is checked in a scratch store; a
  valid one writes the team config, stores it, clones the empty remote and
  pushes, then drafts `role.granted` decider and dev (scope team) and this
  node's `key.registered`. The API re-reads `config.toml` when it changes, so
  the team is served without restarting `serve`.
- **Serve.** Listens on 127.0.0.1 and ::1 at one port (`http://localhost:7340`;
  browsers refuse IP addresses as RP ID) and stops with exit 2 if another
  process holds either address. The CLI warns when the two addresses answer as
  different nodes (spec question 0006). Serves the built web app from
  `--web-dir`, `AGATHA_WEB_DIR` or the checkout's `web/dist`, with `/register`
  and `/sign` answered by `index.html`; every response has a CSP with
  `frame-ancestors 'none'` and `Referrer-Policy: no-referrer`. The background
  thread ingests (`ingest git` and `ingest ci` for linked repositories of teams
  whose node key is registered) at start and every `--ingest-interval` seconds
  (default 300, 0 disables), then syncs every `--sync-interval` seconds. A
  failing repository, team or round is logged and the loop goes on.

## As built (phase 4)

- **Inbox.** `GET /api/t/{team}/inbox/{person}` answers `{person, at, items}`:
  the items of the projection's `inbox` whose `to` includes the person, in the
  projection's order, with `evidence` expanded to `{id, kind, result, task?}`
  and, for signals, decisions, queue, dependency and task proposals, the
  subject's document as `entity`. 404 for a person or team not on the node.
  The node filters by `to` only; items, recipients and order come from core
  (CLAUDE.md, invariant 1; `docs/specs/01-core.md`, "Inbox").
- **Stored projection.** `fresh_state` also rebuilds the stored projection when
  its `projection_version` differs from core's, so an upgraded node never
  serves a document of an older shape.
- **Inbox actions** (decision 0054; module `inbox`). Each inbox item also
  carries `drafts` (`{id, short, type}` of this node's unsigned drafts of that
  person acting on it) and, for an initiative scope, `scope_title`. `POST
  /api/t/{team}/drafts {type, data}` (API token or web session) drafts
  `decision.signed`, `decision.rejected`, `signal.handled` or `task.created`
  (with `proposal`) for the node's person when the item named in `data` is open
  in that person's inbox: 201 `{draft}`, 403 other types, 422 data refused by
  core's model or no item field, 409 item not open or already acted on by an
  unsigned draft, 404 team not on the node. `GET /api` adds `persons` (the
  node's person in each team) and `kinds` (each listed log's kind: `project`,
  or `organization` for an organization's own log; the web offers projects
  only, record 0175). `agatha inbox [--team] [--port] [--open]`
  prints the open items per team and a one-use link to the inbox (`/`).
  `agatha signal handle <signal> --action TEXT` drafts `signal.handled` for a
  raised signal open in the person's inbox, with the same checks, and prints
  the Sign page link (decision 0052).
- **Decision view** (decision 0058; module `decisions`). `GET
  /api/t/{team}/decisions/{id}` answers core's document as `decision` with
  `scope_title`, `proposed` (`actor`, `ms`), the proposal's `anchors` and
  `rule` (or null), `steps` (each transition in `history`: `id`, `type`,
  `actor`, `ms`, `choice`, and `supersedes` / `superseded_by` from core's
  `supersedes`), `gates` (gates whose `rules` name the decision, with their
  `results` from `gate_results`), `person` (the node's person), `actions`
  (`agatha_core.projection.decision_actions` for that person) and `drafts`
  (that person's unsigned drafts acting on it). 404 for an id that is not a
  decision. `POST /api/t/{team}/drafts` also drafts `decision.superseded`
  (`original`, `choice`; `original`, `by` since decision 0064) when
  `decision_actions` allows it (409 otherwise, or for a decision another
  unsigned draft acts on), and the draft context names
  the decision for `original` as for `proposal`. With a web directory, the
  node serves the app at `/t/{team}/decisions/{id}`.
- **Task view** (decision 0060; module `tasks`). `GET /api/t/{team}/tasks/{id}`
  answers core's document as `task` with `initiative_title`, `basis`
  (`agatha_core.task_view.task_basis`), `timeline` (each event of
  `task_events`: `id`, `type`, `actor`, `ms`, `data`, and `invalid` with the
  authority reason), `sessions` (with `summary`, decrypted by the node, only
  for a request with the API token or a web session), `evidence` (with `actor`,
  `ms`, `refs`), `gate_results` (gate -> target -> result, on the task and its
  PRs), `gates` (those named), `decisions` (`task_decisions`, each with its
  `id`), `tasks` (`title`, `state` of the tasks it names), `anchors` (distinct
  anchors and refs of the timeline), `person`, `actions` (`task_actions`) and
  `drafts`. 404 for an id that is not a task. `POST /api/t/{team}/drafts` also
  drafts `task.cancelled` (`task`) when `task_actions` allows it (409
  otherwise, for an unknown task, or while another unsigned draft acts on it);
  the draft context adds `task_title` and `task_state`. The decision view adds
  `tasks` (the tasks of its initiative; empty for the team scope). The node
  serves the app at `/t/{team}/tasks/{id}`.
- **Signals and conflicts** (decision 0062). A signal's `entity` carries
  core's `raised_by`. A conflict item adds `conflict_events` (each of its
  `events` as recorded: `id`, `type`, `actor`, `ms`, `data`, and `titles` of
  the tasks a `tasks` list names), `actions`
  (`agatha_core.projection.conflict_actions` for the person) and, for a
  decision conflict, the decision as `entity`; its `drafts` are the unsigned
  drafts that resolve it. `POST /api/t/{team}/drafts` drafts
  `decision.superseded` on a conflicted decision when `decision_actions`
  allows it, and `queue.confirmed` only to resolve an open queue conflict the
  person may resolve (409 otherwise); a draft's context names the tasks it
  lists (`task_titles`). The Decision view adds `resolution` for
  a conflicted decision (null when no event resolves it).
- **Invalid events listed** (decision 0068). SPEC section 8 says invalid
  events are "stored and listed". `GET /api/t/{team}/invalid` answers
  `{events}`: every stored event that failed the structural check, in arrival
  order, with `seq`, `id`, `type`, `reason` and `detail` (`id` and `type` null
  for a body that is not an event). `agatha verify` lists them after its
  checks; a kept invalid event is not a problem, so verify still exits 0. A
  person event signed with a node key, posted to `POST /events` or pushed into
  the log by another node, shows there (`scheme_not_allowed`, or
  `key_class_mismatch` when it claims the passkey scheme).

## As built (spec resolutions, 2026-10-22)

Spec questions 0001 to 0005 are resolved (decision 0040); this supersedes the
open points of decision 0033 that they listed.

- **Closed PRs.** A PR seen open (`pr_opened` in the log) and later closed
  without merge emits `delivery.observed(pr_closed)` once, with `ref` = PR number
  and the `pr` anchor only; its commits are not fetched again. A PR first seen
  closed without merge is still not emitted.
- **Several trailers.** A commit is emitted once every session its
  `Agatha-Session` trailers name is known to the node, and deferred until then
  (`node_deferred`); before, it was emitted as soon as one was known. `session`
  is the first trailer and `sessions` lists all of them, without repeats, when
  there are several. Every entry is now a reference for the projection, so none
  may dangle.
- **CI evidence** is unchanged (`repo`, `ref` = `<run id>/<attempt>` and a commit
  anchor); the projection now lists it under the tasks of the PRs containing
  the commit.
- **MCP.** `agatha_history` for a task includes commit deliveries listing one
  of its sessions in `sessions`.

## As built (dogfood metrics)

`agatha metrics [--from DATE] [--to DATE] [--format md|json]
[--utc-offset=±HH:MM] [--notes FILE] [--team]` (decision 0057; module
`metrics`) prints, per day and in total, what `agatha_core.metrics` reads from
the log cut at the end of `--to` (default today) and the State projected from
it: sessions started and ended by tool and those still open; commits of merged
PRs (as merged) and how many carry `Agatha-Session`; their merge (squash)
commits apart; commits with the trailer never in a PR or dropped from one by a
rebase; PRs first seen before any session (history imported with the team),
left out of the percentages; tasks done, on the day of their last PR merge or
close-gate evaluation; decisions proposed, signed and rejected, with the time
to the first signature or rejection; signals raised and handled, with the time
to handling. The node adds `agatha verify` (read-only), the number of failures
per day in `hooks.log` of the node home (never their text) and the
`missing-context` and `manual-step` entries of the notes file (default
`docs/dogfood/notes.md` in the current directory, when present). Days start at
`--utc-offset` (default this machine's offset now); negative offsets need the
`=` form. Exit 2 for a bad date, offset, window or notes path; the report
itself always exits 0, with the `verify` result inside.

## As built (supersession chain, decision 0064)

- `GET /api/t/{team}/decisions/{id}` adds `chain` (core's
  `decision_chain`, each decision's `id`, `subject`, `state`, `scope`,
  `alternatives`, `choice`, `superseded_by`, `pending_by` and `replaces`) and
  `replacements` (core's `replacement_candidates` in the decision's scope, with
  `subject`, `state`, `proposed_by` and the proposal's `ms`, oldest first;
  empty unless the person may supersede it). A supersession step carries `by`
  and `by_subject` instead of `choice`.
- `POST /api/t/{team}/drafts` also drafts a person `decision.proposed` (it
  acts on no item). A `decision.superseded` names `original` and `by`; `by`
  must be a replacement candidate or the person's unsigned `decision.proposed`
  draft (409 otherwise). The draft context adds `by_subject`, with `by_state`
  for a decision or `by_draft` for an unsigned proposal.
- `agatha decision supersede ORIGINAL --by DECISION` drafts the supersession;
  with `--subject` and `--alternative` (repeated, `--recommended` index or
  text) it first drafts the person's proposal, in the original's scope and
  with its anchors. Both use the node's checks (`inbox.check_supersession`).

## As built (Settings, decision 0066)

- **Members.** `GET /api/t/{team}/members` (module `members`) answers `team`,
  `name`, `person` (the node's), `node`, `actions` (`team_actions`), `roles`
  (the catalog's), `role_scopes` (`{scope, title}`), `members` (core's
  `members`, each role as `{scope, title, role, warnings}`, each key with
  `actions`, `warnings`, `this_node` and `on_this_node`, and the member's
  `actions` from `person_actions`) and `drafts` (unsigned access drafts with
  the `person` each is about). 404 for a team not on the node.
- **Settings drafts.** `POST /api/t/{team}/drafts` also drafts `person.added`
  (person id `p_<name>`, not a member nor in a waiting draft), `role.granted`
  (scope in `role_scopes`; the person a member or in a waiting `person.added`;
  role not held there), `role.revoked` (role held) and `key.revoked` (a key
  `key_actions` allows): 403 when core does not allow it, 409 for a conflict
  with the State or a waiting identical draft, 422 for data. `key.registered`
  is refused (403): passkeys come from a registration, other keys from
  `agatha key register`. A `key.revoked` draft's context adds `key_person`,
  `key_class` and core's `warnings`; a `role.revoked` draft's, its `warnings`.
- **Registration.** Options for a team on this node add `excludeCredentials`
  (the person's registered, unrevoked passkeys on this node). Ceremonies are
  keyed by team and person. A team registration checks `person_actions`.
- **Invitations.** `POST /api/t/{team}/invitations {person}` (API token or web
  session; 201 `{person, url}`, 404 not a member, 403 when `person_actions`
  refuses) writes a one-use code with `invitation: {team, person, invited_by}`
  under `web-codes/` and answers `<team origin>/invite#c=<code>`. `POST
  /api/web/invitation {code}` answers `{token, expires_in, team, name, person,
  invited_by}` (401 for a used, expired or plain code; `/api/web/session`
  refuses invitation codes). The token reaches only `POST
  /api/invitation/register/options` and `.../verify`, once: options for the
  invited person (`authenticatorAttachment: cross-platform` unless it is the
  node's person); verify stores the credential in the map and drafts
  `key.registered` with the node's person as actor; the answer adds `signer`.
- **CLI.** `agatha settings [--port] [--open]` prints a one-use link to
  `/settings`. The node serves the app at `/settings` and `/invite`.

## As built (rules and gates in the web, decisions 0088 and 0089)

- **Gates.** `GET /api/t/{team}/gates` is `gates.view_all` (decision 0087):
  `at`, and `gates` by id with `{point, strict, evaluators, rules, results,
  disputes}`. Decision 0089 adds, without changing those:
  - per gate, `configured_by` and `ms`, with the gates in configuration order;
  - `team`, `person`, `actions` (`gate.configured` per core's `gate_actions`)
    and `points` (the catalog's);
  - `rules` (the versions in force, oldest first) and `rule_docs` (every
    version a gate lists or the form offers: rule, origin, scope, scope title,
    `in_force`, and its decision's subject and state);
  - `evaluators` (the active node keys registered for a node) and `keys`
    (`{person, node, active, this_node}`, null for an unregistered key);
  - `targets` (task titles) and `drafts` (the person's unsigned
    `gate.configured`).
- **Gate drafts.** `POST /api/t/{team}/drafts` also drafts `gate.configured`,
  checked by `gates.check_configure`, which `agatha gate configure` uses too
  (its refusals exit 2 with the same message):
  - 422 for data, or a strict gate without evaluators;
  - 403 unless core's `gate_actions` allows it;
  - 409 for a rule version out of force for good (a rule is accepted when it
    is in force, its decision is proposed, or it is an unsigned
    `rule.defined` or proposal with a rule on this node; a retired rule is
    refused), or a gate to replace that is unknown or already replaced
    (decision 0098);
  - 409 for an evaluator that is neither an active node key of a node nor in
    an unsigned registration of one;
  - 409 for a waiting identical draft.

  The draft's context adds `rules` (each version's rule, origin, in_force,
  subject) and `keys`. `gates.configure_data` builds the data.
- **Views.**
  - The decision view adds `rule_version`, `keys` and `targets`, and per gate
    `evaluations` (the last 10, latest first, from core's `gate_evaluations`,
    with only the violations naming the decision and `other_violations`) and
    `disputes`.
  - The task view adds `evaluations` (behind its results), `disputes` (on its
    targets) and `keys`.
  - An evaluation is `{id, gate, target, target_key, commit, scanner_version,
    index_hash, rule_versions, result, violations, actor, key, trusted, ms,
    invalid?}`.
  - A dispute is `{gate, target, events, signals: [{id, state}],
    resolved_by?}`, with full evaluations.
- **Inbox.** Gate evaluations in `conflict_events` add `key`. A
  `gate_disputed` item adds `gate_doc`, `trusted` on each evaluation and
  `keys`. A `rule_violation` item adds `rule_docs`. Both add `target_title`
  for a task target.

## As built (Board and History, decision 0109)

- **Board.** `GET /api/t/{team}/board` (module `board`) answers `{at,
  initiatives}`: each initiative in the order of its `initiative.created` in the
  log, with `id`, `title`, `state`, `priority`, `repos` and `tasks` in core's
  order, each `{id, title, state, prs: [{repo, number, state}], blocked_by}`.
  Read from the State only; no other method is routed (405).
- **History.** `GET /api/t/{team}/history?anchor=<JSON>` (module `history`)
  keeps its events and adds to each `anchors` (those that matched), `tasks`
  (core's `task_events` lists it), `decisions` (its proposal or `history`) and
  `invalid` (authority reason); the answer adds `tasks` (`title`, `state`) and
  `decisions` (`subject`, `state`) of those named.
- **Web pages.** The node serves the app at `/board` and `/history` too.

## As built (briefs in drafts, decision 0108)

- **Content in person drafts.** `TeamNode.draft(type, data, brief=None)` seals
  `{kind, text}` (`task.brief` for `task.created` and `task.updated`,
  `initiative.brief` for `initiative.updated`, `decision.rationale` for
  `decision.proposed`) with a key of the draft's scope and puts `content` into
  the body, so the passkey signs its hash. Scope (`drafts.content_scope`):
  `data.initiative`; for `task.updated` the task's initiative from the
  projection or from the unsigned `task.created` draft; `data.scope` for a
  decision. Without a registered encryption key the draft is refused with the
  message of session summaries (`agatha key register --encryption`); an empty
  brief, or a brief on another type, is refused too.
- **Rebuilds.** `TeamNode.discard` keeps each rebuilt draft's content, and
  seals it again when the rename changes its scope (a task in an initiative
  whose draft was rebuilt: the old key scope's wrap records name the old id).
  The local ciphertext of discarded content, and of content sealed again, is
  deleted; a copy already pushed to the `content` branch stays there,
  unreferenced.
- **Draft summaries.** `drafts.summary(..., readable)` adds `content {kind,
  state, text}` (`state` `available`, or `suppressed` / `unavailable` with a
  `reason`; text of another kind is `unavailable`, reason `kind`) and, for a
  `task.created` accepting a proposal, `proposal_content` (the proposal's
  brief). The routes behind `draft_access` (API token or web session) decrypt;
  the invitation's `key.registered` carries none. The Sign page of decision
  0113 shows `content.text`. `context.decision_subjects` names the decisions
  of `implements` (in the log or drafted).

## As built (briefs in the web, decision 0121)

- **Task view.** `GET /api/t/{team}/tasks/{id}` adds `brief` (`{state, text?,
  reason?, event, by, ms}`, or `{state: "none"}`), `implements` (core's
  `implemented_decisions`, each with its `rationale`, and the `subject` of its
  `chain_end`), `open_questions`, `depends_on` and `blocks` (core's
  `open_questions` and `task_dependencies`). It reads them through
  `task_context.brief_of` and `rationale_of`, as `agatha_task_context` does. A
  timeline entry whose event carries content adds `carries_content: true`.
  `actions` lists `task.updated` (core's `task_actions`) next to
  `task.cancelled`.
- **Decision view.** `GET /decisions/{id}` adds `rationale` (`{state, text?,
  reason?, by}` or `{state: "none"}`) and `implemented_by` (`[{id, title,
  state}]` of core's list); `decision.implementation` is core's.
- **Initiative.** `GET /initiatives/{id}` (module `initiatives`) answers `{id,
  initiative: {title, state, priority, repos}, brief, tasks: [{id, title,
  state}], person, actions, drafts}`; `actions` is core's
  `initiative_actions`. 404 for an id that is not an initiative. The node
  serves the app at `/t/{team}/initiatives/{id}`.
- **Plaintext.** Briefs and rationale are decrypted only for a request with the
  API token or a web session; any other read gets `{state: "unavailable",
  reason: "no_access"}` with the provenance (spec question 0043, item 3).
- **Drafts.** `POST /api/t/{team}/drafts {type, data, brief?}` seals `brief`
  into the draft's content (`TeamNode.draft`, decision 0108). It also drafts
  `task.updated`, when core's `task_actions` lists it, with `implements` naming
  decisions of the log (else 409), and `initiative.updated` with `changes: {}`
  (else 422), when core's `initiative_actions` lists it. An update with no
  change and no brief is refused (422). Both act on their task or initiative:
  a second unsigned draft acting on it is refused (409).
- **New tasks and initiatives (W1, decision 0133).** `POST
  /api/t/{team}/drafts` also drafts `task.created` with no `proposal`, in a
  signed initiative whose `actions` (core's `initiative_actions`) list
  `task.created`, with `implements` naming decisions of the log (else 409) and
  its brief as content; and `initiative.created` when core's `team_actions`
  lists it, its repos checked as slugs (422). `initiative.updated` may name
  the person's own unsigned `initiative.created` draft, so an initiative and
  its brief are signed in one batch. The Board adds `actions` (core's
  `team_actions`) and, per initiative, `actions` and, when they list
  `task.created`, `decisions` (`id`, `subject`, `state`; core's
  `initiative_decisions`); the initiative page adds `decisions` the same way.
## As built (queues and dependencies, decisions 0116 to 0118)

- **Planning** (module `planning`). `agatha serve` runs `plan_all` after each
  sync: for every team, `propose_queue` emits a system `queue.proposed` (source
  `agatha`) for this node's person when core's `queues.due` says the order
  changed, with `basis {algorithm: "queue/1", events}` the heads it computed on;
  then `propose_overlaps` emits `dependency.proposed` with `origin: code` for
  the pairs of queued tasks of different people that share files, where this
  node's person owns the waiting task, once per pair. A node whose key is not
  registered proposes nothing.
- **Inbox.** Proposal items add `actions` (core's `proposal_actions`) and
  `task_titles`. `POST /api/t/{team}/drafts` drafts `queue.confirmed` (exactly
  the proposal's tasks, else 422), `proposal.dismissed`, `dependency.confirmed`
  and `dependency.withdrawn` when core says the person may (409 otherwise); a
  queue confirmation no longer needs a conflict. Drafts on a queue proposal act
  on the person's queue (one at a time). A draft's context adds
  `proposal_kind`, and `dependency` (`from`, `to`, their titles, `origin`,
  `state`), `queue_person` or `proposal_title`.
- **Lists of proposals (decision e0e7a851).** A `dependency_proposals` item
  adds `actions` (core's `list_actions` on all its proposals), `entities` (each
  dependency as the State shows it) and `task_titles`, and lists the drafts
  that act on any of its proposals. The drafts route accepts
  `dependency.confirmed` and `proposal.dismissed` with `proposals` when every
  id is a proposal core says the person may sign it on (409 otherwise, naming
  the first that is not) and no unsigned draft of the person acts on any of
  them (409); a malformed list is 422. A list draft's context adds `listed`:
  each proposal's `id`, `kind` and, for a dependency, its tasks, their titles,
  `origin` and `state` (a task proposal's `title`, a queue proposal's
  `person`), and `proposal_kind` when they share one.
- **Board.** `GET /api/t/{team}/board` adds `queue` for the node's person:
  `{person, proposal, tasks, confirmed}`, the latest queue proposal open in
  their inbox with its tasks (`id`, `title`, `state`) and their confirmed queue.
- **MCP.** `agatha_my_queue` adds `proposal` (`id`, `tasks`) when a queue
  proposal waits for the person.

## As built (close gates evaluated by the node, decision 0119)

- **Serve.** After planning, `agatha serve` runs `close_all` after each sync:
  for every team, `gates.evaluate_close_gates` emits the close-gate evaluations
  core's `rules.close_evaluations_due` says are due from this node's key, as a
  system `gate.evaluated` (source `gate`), then raises the signals of open
  disputes. Spec 05, "Close gates evaluated by the node", says which gates,
  tasks and commit. A node whose key is not registered evaluates nothing.
- **Ingestion.** `agatha ingest ci [--path P] [--since D]`: `--since` lists the
  runs created since `D`, ignoring the cursor, because a re-run keeps its run's
  `created_at`. Each listing replaces the repository's rows of the node table
  `node_ci_open`, the commits of the runs still open, which close gates wait
  for (`ingest.ci_running`). Then it lists by `head_sha` the runs of the commits
  at fault in this node's failed close-gate results (core's
  `rules.close_rerun_commits`): conditional requests, at most 50 commits per
  repository and cycle in turn (cursor `github-reruns:<repo>`), so a re-run is
  ingested at the next cycle (decision 0120).

## As built (change-management report, decisions 0125 and 0126)

- **Command.** `agatha report changes --from DATE --to DATE [--repo R]...
  [--format md|json|pdf] [--utc-offset=±HH:MM] [--output FILE]`. It lists the
  PRs merged from `--from` to `--to`, by merge day at `--utc-offset` (default:
  this machine's offset now). `--repo` is repeatable and takes `host/path` as
  linked. The output goes to stdout, or to `--output`. A PDF is refused on a
  terminal. Exit 2 for a bad date, window, offset or repository.
- **Document.** Core's `agatha_core.report.changes` computes it from the whole
  log (spec 06, "Change-management report"). The JSON follows
  `docs/specs/report.schema.json`: indent 2, sorted keys, a final newline. The
  same log, window and repositories give the same bytes. No clone is read.
- **Markdown and PDF** render the same document. The PDF uses fpdf2 core fonts
  in Windows-1252, with an outline: Summary, Changes, then one entry per change.
  Its creation date is the window's last day.
- **Ingestion.** A `pr_merged` from GitHub carries `merged_at`. When a merge is
  first seen:
  - The PR's reviews are listed
    (`GET /repos/{owner}/{repo}/pulls/{number}/reviews`). Each submitted one
    becomes `evidence.recorded(review)`:
    - `reviewer`: the login;
    - `result`: the state in lower case;
    - `ref`: `<number>/<review id>`;
    - refs: the `pr` anchor and the reviewed commit.
  - `github_repo(link, report, clone)` reads the files the merge commit changes
    from the repository's linked clone, against its first parent
    (`ingest.commit_files`). The `pr_merged` carries `changed_files`, and one
    `file` anchor per file at the merge commit, sorted by path, at most
    `MAX_FILE_ANCHORS` (200). Paths that are not UTF-8 NFC text are left out.
  - A merge commit not in the clone leaves the files unrecorded. Ingestion never
    fetches, and the ingest summary lists those merges ("merges without their
    files").

Readings: spec question 0045 (resolved).

## As built (phase 6 T10: `agatha open`, `agatha trace set`, decision 0128)

- **`agatha open [PAGE] [--team] [--port] [--open]`** prints a one-use URL like
  `agatha inbox` (`open_page`, decision 0036) and opens it from a terminal.
  PAGE is a page name (`inbox`, the default, `board`, `history`, `sign`,
  `settings`) or the id or prefix of a task, decision or initiative in the
  team's log, which opens `/t/<team>/tasks/<id>`, `/decisions/<id>` or
  `/initiatives/<id>` (parts URL-encoded as `web/src/routes.ts` does). A web
  session still lives in one tab; the page without one names `agatha open
  board`.
- **`agatha trace set --level N [--scope S]`** drafts `trace_level.changed
  {scope, level}`; it refuses a person who is neither admin nor decider of the
  team or of that initiative (core's `holders`). The Sign page titles it "Set
  trace level".
- **`--implements`** of `task create` and `task update` takes one value per
  option, repeated or comma-separated, before or after the task argument.
- **Tests.** `node/tests/test_inbox_drafts.py` (links to pages and entities,
  each code exchanged once), `node/tests/test_e2e_board.py` (a new tab gets the
  "no session" message, then lands on the Board and on a task from `agatha
  open` links), `node/tests/test_trace_levels.py`, `node/tests/test_briefs.py`.

## As built (pilot B1: own-node signing, decisions 0129 and 0130)

- **Key requests.** `agatha key request --presence [--new] [--team] [--port]
  [--open]` writes an invitation code with `invitation: {team, person,
  invited_by, request: true}` for this node's person, and prints
  `<origin>/invite#c=<code>`. `POST /api/web/invitation` adds `request` to its
  answer. The options of a request have no `authenticatorAttachment` and
  exclude every credential of the person in the map. They need neither the
  person in the log nor `person_actions`, but 403 if the invitation's person
  is not this node's. Verify stores the credential and drafts nothing. It
  answers `{key, request: {team, person, key, token, fingerprint}}`
  (`agatha_node.keyrequest`), and the session ends. Run again, the command
  prints the token and fingerprint of each of the person's credentials whose
  key is not in the log. If the log holds a passkey of the person, it says so
  and stops (`--new` goes on).
- **Registering a request.** `agatha key register --presence --person P
  --request TOKEN` checks the token (format, person id, key id of P, P-256
  point, team, `--person`), the key id (free, or this very passkey: "already
  registered"), and that P is a member or added by a waiting `person.added`
  draft of this node's person. The signer must be allowed: `person_actions`,
  or `team_actions` for a person being added. It prints the fingerprint and
  drafts `key.registered`. A presence `key.registered` draft's context carries
  `fingerprint`.
- **`key register --node --encryption`** drafts both keys. `--for-node` goes
  with `--node` alone.
- **`team join`** prints `warning: ...` on stderr for a person not in the
  log, without a role or without a passkey. On stdout it prints `next:
  agatha key register --node --encryption` for this node's unregistered keys.
- **`team create --origin`** is repeatable.
- **Passkeys learned from the log.** `POST /api/webauthn/sign/options` and
  `POST /api/t/{team}/webauthn/sign/batch/options` answer `allowCredentials:
  []` when the map has no registered, unrevoked passkey of the person but the
  log has one (409 when neither has). For a credential id not in the map, the
  signature routes compute `key_id_for_credential(person, id)`. They answer
  403, storing nothing, unless the id is base64url of 1 to 1023 bytes and the
  key is a registered, unrevoked presence key of the person. The event is
  signed with that key. The credential, with the public key of the key's
  registration event, goes into the map only when core stores an event valid
  and not a duplicate. A credential already in the map whose key is not a
  registered, unrevoked presence key of the person in this team gets the same
  403.
- **Tests.** `node/tests/test_key_requests.py` and
  `node/tests/test_e2e_own_node.py` (three nodes, one port each, all of them
  team origins). `node/tests/e2ekit.py` serves several homes (`serving`).

## As built (a repository's history from a date, decision 0134)

- **`--since D`** on `agatha ingest git` and `agatha ingest ci` takes
  `YYYY-MM-DD` (its start in UTC) or `YYYY-MM-DDTHH:MM:SSZ`; any other form is
  a usage error (exit 2), because GitHub's listings take ISO 8601 only.
- **`ingest git --since D`** walks the commits since `D` and lists the PRs
  updated since `D` instead of since the cursor `github-pulls:<repo>`. It
  skips those merged before `D`. Each PR is ingested as usual: `pr_opened`,
  then for a merge its reviews and `pr_merged` with `merged_at` and file
  anchors (decision 0125). The listing is not a conditional request, since an
  ETag stored by the regular ingestion would answer 304. The cursor never
  moves back, so the regular ingestion goes on from where it was.
- **Changes without a task.** A merged PR that no task claims keeps
  `tasks: []` in the State's `prs.<key>`. `GET /api/t/{team}/state` and the
  MCP tool `agatha_status` list them as `changes_without_task`. In `agatha
  report changes`, the fact `without_task` counts them, the Markdown and PDF
  show the row "Changes without a task", and each one is titled "change
  without a task".
- **Idempotent** with the regular ingestion: both look up the same
  `(type, kind, repo, ref)` before emitting.
- **Tests.** `node/tests/test_ingest.py` (`since_history.json`) and
  `core/tests/test_report.py`.

## As built (a repository's dependency summary, decision 0136)

- **`agatha baseline graph`** indexes `--commit` (default `HEAD`) of the
  checkout at `--repo` (default `.`) in a clean temporary worktree, as gates
  do (`--setup`, `--bin-dir`), then runs `agatha-scan graph`. It needs no team.
- **The summary** (`agatha_node.baseline.summarize`, format 1) reads only the
  graph. Modules are the first directories below the directories every file
  shares, and below any wrapper directory (decision 0187): a directory whose
  files, other than an `__init__.py`, all sit in one subdirectory; or, when
  no package above it was split, a package with only `__init__.py` and
  subdirectories, or one with two or more subpackages holding at least 90 %
  of its files (a Django project package beside `urls.py`, `asgi.py`,
  `wsgi.py`). `module_roots` in a committed
  `.agatha/baseline.toml` lists directory globs that are modules, over the
  automatic rule. The Modules table is sorted by files. Candidate layers come top first: a module's layer is the longest
  chain of module dependencies below it, and the modules of one cycle share a
  layer. Modules with no dependency to or from another module are listed as
  `independent`. The summary also lists the heaviest module and file edges
  (`--top`, default 10), module and file cycles (strongly connected
  components), and external packages with their references, files and modules.
  `--top` also limits the candidate rules, the layers rule first; the layers
  rule leaves out the modules of a module cycle.
- **Output.** JSON at `--out` and Markdown next to it (`.md`). By default
  both go to `.agatha/baseline/graph.json` and `graph.md` in the repository,
  with a `.gitignore` that keeps them out of git. Stdout gets the Markdown, or
  the JSON with `--json`.
- **MCP.** `agatha_repo_summary` returns that file of the agent's linked
  repository, with `head` and `stale` (whether it is of another commit).
- **Tests.** `node/tests/test_baseline.py` (the scanner's fixture graphs,
  recorded in `node/tests/fixtures/scanner/`, and the real scanner where it is
  installed) and `node/tests/test_mcp.py`. The summary of agathaOS is
  recorded in `docs/dogfood/baseline-graph.md`, its modules before and after
  decision 0187 in `docs/dogfood/baseline.md`.

## As built (hosted mode and passkey login, decision 0139)

- **Hosted mode** is the config table `[hosted] origin = "https://app.<domain>"`
  (`http://localhost:<port>` is accepted for tests). `agatha hosted --origin
  URL` turns it on, `--off` turns it off. One node then serves every person of
  its teams. The node's own person (the server's service person, decision
  C0.3) is who the API token acts for. A local node, with no `[hosted]`, is
  unchanged.
- **Login.** `POST /api/t/{team}/login/options` answers assertion options
  with a random challenge, the hosted origin's host as `rpId` and no
  `allowCredentials`. `POST /api/t/{team}/login {credential_id, client,
  authenticator, signature}` checks the assertion (WebAuthn L3 section 7.2:
  type, challenge used once within 5 minutes, origin equal to the hosted
  origin, no cross-origin, rpIdHash, UP and UV, BS without BE) against every
  registered, unrevoked presence key of the team. The key that verifies names
  the person, who must hold a role in the team (403 otherwise). It answers
  `{team, person, key}` and sets the cookie
  `agatha_login` (HttpOnly, SameSite=Strict, Path=/, Secure on https, 12
  hours). The credential id goes into the map at the first login, unless the
  map holds it for another key (401). `POST /api/logout` ends the session.
  The one sign-in button of the web app uses `POST /api/login/options` and
  `POST /api/login` instead (decision 438e6989): the same checks for every
  team of the node, and one cookie with a login in each team where the
  passkey is an active key of a person with a role; it answers
  `{logins: [{team, person, key}]}`, 401 when no team's key verifies, and 403
  when only persons without a role match. A team's ceremony does not answer
  it (409), nor the reverse.
  Sessions live in the memory of `agatha serve`. The login routes answer 404
  on a local node, and 409 when the hosted origin is not one of the team's.
- **Who a request acts for.** With the API token: the node's person. With
  the cookie: the person signed in to that team. Reads need one or the other,
  even from loopback, because a reverse proxy connects from it. `GET /api`
  answers anyone, with `hosted` and `persons` holding only the teams of the
  login. A person reads only their own inbox (403 otherwise). Board, task,
  decision, initiative, gates and members views use the signed-in person.
  Drafts are made in their name. `GET /api/drafts` lists only theirs. Signing,
  batch signing and discarding another person's draft answer 404. Passkey
  registrations are signed by the signed-in person, and invitations by
  whoever issued them. Briefs, rationale and summaries are decrypted only for
  a person holding a reader role in the team scope.
- **Writes with the cookie** (any method but GET, HEAD and OPTIONS, without a
  bearer token) must carry `Origin` equal to the hosted origin (403
  otherwise). `POST /api/web/session` answers 403: no entry code opens a
  session there.
- **Ceremonies** (registration, signing, batch signing, invitations) run at
  the hosted origin, and 409 when the team does not list it.
- **Per-person draft chains**, hosted or not. A draft's parents are the
  store's heads and the unsigned drafts of the same person it needs. Blockers,
  batches and discards follow those drafts, so one person's drafts never block
  another's. Draft `seq` stays per team.
- **First passkey at the hosted origin.** An admin adds the origin with
  `agatha team origin --add URL` (drafts `team.origin_added`, decision 0137)
  on their own node. On the server, `agatha key request --presence --person
  P` prints `<hosted origin>/invite#c=<code>`. P creates the passkey there,
  the page shows the request token, and an admin registers it with `agatha
  key register --presence --person P --request TOKEN`, signed by a passkey
  that already works. `--person` is refused on a local node. A passkey is
  bound to the host it was created for, so on a hosted node P's registered
  passkeys count only when they are known to sign at the hosted origin (this
  node holds their credential, or a person event of theirs was signed there);
  passkeys that never signed there are named and a new one is created without
  `--new`.
- **Links.** On a hosted node the CLI prints the page at the hosted origin and
  "sign in with your passkey there" instead of a `#c=` link (`agatha sign`,
  `open`, drafts); only invitations keep their code.
- **Web.** The app reads `GET /api`. On a hosted node with nobody signed in it
  shows the sign-in page (one button per team); signed in, the header shows
  "Signed in as P" and Sign out. The login is an account session (record
  0160).
- **Passkeys without `getPublicKey()`.** When the browser or a passkey manager
  (LastPass) answers null, or lacks `getPublicKey()` and
  `getAuthenticatorData()`, the page reads the authenticator data from
  `attestationObject` and builds the SPKI from its COSE key
  (`web/src/fixtures/attestation-none.json`, a recorded registration).
- **Tests.** `node/tests/test_hosted.py`,
  `node/tests/test_e2e_hosted.py` (two persons in Chromium on one node) and
  `web/src/LoginPage.test.tsx`.

## As built (one RP ID, decision fe6874c9; decision record 0159)

- **Adding the RP ID.** `agatha team rp-id --add <domain>` drafts
  `team.rp_id_added` (admin), signed on the Sign page like
  `team.origin_added`.
- **Ceremonies.** The RP ID of a registration or signature is the team's
  latest RP ID at an origin with a registrable domain, and the origin's host
  elsewhere (`localhost`, `*.localhost`, IP addresses: browsers do not let
  them use another host's RP ID, WebAuthn L3 section 5.11.1, recorded in
  `spec/reference/fixtures/ror-chromium.json`). A registration verifies with
  the origin's host or a team RP ID; the credential map records which.
  The organization batch of the server uses an RP ID every log of the batch
  has. Login (`login.py`) does the same: a team's sign-in uses its latest RP
  ID, the one-button sign-in an RP ID every team on the node has, and an
  assertion verifies with the host or a team RP ID.
- **`GET /.well-known/webauthn`** on a hosted node whose host is a team's RP
  ID: `{"origins": [...]}`, the origins of every team that added it, without
  the RP ID's own host and without origins that have no registrable domain;
  404 elsewhere.
- **Tests.** `node/tests/test_related_origins.py`, on the Chromium recording
  (`spec/reference/record_ror.py`).

## As built (account sessions and local entry, P15.11)

Decisions 5f7c3535 (access and signing are separate: an account session of 30
days) and ec1fecee (`agatha open` sets a persisted local session once), record
0160. They replace 8ecead04 and 9cfa5ffa, signed by mistake.

- **Account sessions.** `agatha_node.access.AccountSessions` keeps every session
  as the SHA-256 of an opaque token, with its kind (`login` or `local`), its
  logins (team, person, key per team; none for `local`), the browser's
  `User-Agent` (200 characters), and when it was created and last used. The
  table `account_sessions` is node-wide: `sessions.db` next to config.toml
  (mode 0600), or the Postgres schema `agatha_node` when `AGATHA_DATABASE_URL`
  is set (a connection per use, so a node starts while its database is down).
  Never in the log, never in core. The cookie `agatha_login` is HttpOnly,
  SameSite=Strict, Path=/, Secure on https.
- **30 days, sliding.** Each use renews the session (the stored `used_ms` at
  most once a minute) and its cookie (`Max-Age` 2592000 on each `/api/`
  answer); 30 days without use end it, and it is deleted. It survives a
  restart of `agatha serve` or the server.
- **Local entry.** `agatha open [PAGE]`, `inbox`, `sign`, `settings` and the
  draft commands print `http://localhost:<port>/<page>#s=<code>` with a one-use
  entry code (15 minutes, a file under `web-codes/` as before). A browser that
  holds no session exchanges it once at `POST /api/web/session` for a `local`
  session of the node's person; a browser that holds one drops the fragment
  unused (`GET /api` answers `signed_in`). Later visits to localhost, in any
  tab, need no link until the session ends. The page keeps no token. `#c=`
  stays for invitations only. A write carrying the cookie with an `Origin`
  other than the node's own (another site, another port of localhost) is
  refused (403).
- **Revocation.** Each request checks its session against the log. A `login`
  session keeps only the logins whose key is an active presence key of its
  person and whose person holds a role; a `local` session ends when a team of
  the node revoked the node's key, or every role of its person. A session left
  with nothing is deleted, so a stored `key.revoked` or `role.revoked` ends it on
  the next request.
- **Signed-in devices.** `GET /api/account/sessions` lists the live sessions of
  the caller's person (every `local` session on a local node; the `login`
  sessions of the same persons in their teams on a hosted one): id, device,
  logins, created, last used, expiry, `current`. `DELETE
  /api/account/sessions/{id}` ends one (404 for anyone else's). Settings shows
  them first.
- **Web.** When a local node answers that this browser holds no session, the
  page explains that `agatha open` signs it in once, for every tab, until 30
  days without use, that signing still asks for a passkey, and offers the
  command for the page (en, es, pt-BR); a used or expired entry code says so
  first.


## As built (decision graph, decision record 0195)

- **Decision graph.** `GET /api/t/{team}/decision-graph` answers
  `agatha_core.decision_graph.compute(State, valid events)`: `{at, decisions,
  edges, areas, present, timeline, initiatives, tasks}` (`areas` and `present`
  since record 0198). Each decision is a node (in the order of its
  proposal) with its dates, alternatives as text, `choice` and `recommended` as
  zero-based indexes, `chosen`, its initiatives and tasks, the merges of its
  tasks not cancelled and its `point`; edges are `supersedes` and `shares_task`
  (an open set); the timeline is every PR merged, by merge time, with its tasks
  and the decisions they implement; `tasks` gives the title, state and
  initiative of each task named.
- **After a decision.** `GET /api/t/{team}/decisions/{id}/after` answers
  `{decision, point, merges, unrevertable}`: the timeline entries after the
  decision's point, newest first, those without a `merge_commit` apart with a
  `reason` (`no_merge_commit`). A decision with no point answers 409 with
  `detail` and `reason` (`not_signed`, `no_merge_before`); an id that is not a
  decision, 404.
- Both are read-only and behind the read access of `/progress`: on a hosted
  node any person signed in to the project, observers included; 401 without a
  login.
- Since decision record 0196, a node also shows `returns_to` (null on a
  decision that is no return) and `reverted_by`, and the edges include
  `returns_to` (return -> the decision it returns to) and `reverts` (return ->
  each decision it reverted).

## As built (decision lineage, decision record 0198)

- **Areas and lineage.** The graph adds, from the file anchors of each
  `decision.proposed`: per decision `files` (paths in anchor order), `area`
  (the top-level directory of most of its counted files, `"(root)"` at the
  repository root, `"other"` without a file anchor), `in_force` (signed, not
  superseded, not reverted) and `on_path` (in force, or an ancestor of one
  through `supersedes` and `builds_on`); top-level `areas` (`[{id,
  decisions}]`, ordered by each area's first decision) and `present` (the ids
  in force, in canonical order); and edges `builds_on` (later -> earlier, with
  the `files` they share, ignoring files anchored by more than a third of the
  decisions with file anchors). Edges come in the order `supersedes`,
  `builds_on`, `shares_task`, `returns_to`, `reverts`.
- **Led to.** `GET /api/t/{team}/decisions/{id}/led-to` answers `{decision,
  led_to: [{id, subject, via: [{from, kind, files}]}]}`: the decision's
  ancestors through `supersedes` and `builds_on`, nearest first, each with the
  edges that reach it. 404 for an id that is not a decision. Read access as
  the graph: observers signed in read it, 401 without a login.

## As built (returns to a decision, decision record 0196)

- **Return plan.** `GET /api/t/{team}/decisions/{id}/return-plan`, behind the
  read access of the graph, answers `{decision, subject, point, merges,
  unrevertable, decisions, tasks, initiative, title, plan}`: `merges` and
  `unrevertable` as `/after` gives them (newest first); `decisions` (`{subject,
  state}`) and `tasks` (`{title, state, initiative}`) of those merges;
  `initiative`, where the return's task goes by default (the decision's first,
  null when no task implements it); `title`, the return's subject and task
  title; `plan`, Markdown with the merges, the exact commands per repository (a
  branch `agatha/return-<short id>` off the default branch, `git revert
  --no-edit` per merge newest first, `-m 1` for a commit with two parents, a
  push), the pull request to open, and what to do on a conflict (stop and raise
  a signal, never drop later work). 409 with `detail` and `reason`
  (`not_signed`, `no_merge_before`, or `nothing_after` when no merge with a
  merge commit follows the point); 404 for an id that is not a decision.
- **Return.** `POST /api/t/{team}/decisions/{id}/return` with `{"initiative":
  <id>?}`, behind the drafts' access, drafts for the acting person a
  `decision.proposed` with `returns_to` and the merges' `commit` and `pr`
  anchors, its `decision.signed` (choice 0) and a `task.created` implementing
  it, titled like the return, whose brief is the plan. It answers 201 with
  `{decision, initiative, drafts, batch}`: the drafts as `/api/drafts` shows
  them, and `batch`, their ids in signing order, for
  `/api/t/{team}/webauthn/sign/batch/options` and
  `/api/t/{team}/drafts/batch/signature`: one passkey prompt. 403 without
  `decider` in the team or `dev` in the initiative; 422 without an initiative
  when no task implements the decision; 404 for an unknown decision or
  initiative; 409 as the plan. Nothing is drafted on a refusal.
- **Never by an agent.** The emitter refuses a `decision.proposed` with
  `returns_to` (so do `/api/t/{team}/agent/events` and the MCP tools), and
  `POST /api/t/{team}/drafts` refuses one with 422: only the return route
  drafts a return.
