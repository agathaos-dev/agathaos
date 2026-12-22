# agathaos

Package `agatha_node`, command `agatha`: CLI, local daemon, HTTP API, git sync
and ingestion (phase 2); MCP server, agent and git hooks, sessions (phase 3);
person drafts signed with a passkey in the browser (decisions
0035–0037). Specifications: `docs/specs/02-node.md` and
`docs/specs/03-mcp-and-hooks.md` (their "As built" sections list what exists).

```
# Install first: docs/install.md (no package on PyPI yet)
agatha init                                   # node key and config in ~/.agatha
agatha serve                                  # API and web app on localhost:7340, sync, ingestion
agatha team create --name N --log-remote URL --person p_you   # passkey + team.created in the browser
agatha team join --log-remote URL --person p_you
agatha key register --node                    # draft: this node's key, signed in the browser
agatha initiative create --title T --repo github.com/org/repo [--priority P]
agatha task create --initiative ID --title T  # or --from-proposal ID (an agent's task.proposed)
agatha decision sign PROPOSAL --choice a      # or: agatha decision reject PROPOSAL
agatha role grant --role decider [--person P] [--scope team|INITIATIVE]
agatha sign                                   # list waiting drafts and print the page URL
agatha repo link                              # in each code repository
agatha sync                                   # pull, import, push
agatha ingest git && agatha ingest ci         # commits with Agatha-Session trailers, PRs, CI runs
agatha ingest deploy --repo github.com/acme/api --commit SHA --env prod
agatha state [--at EVENT]                     # computed state (JSON)
agatha verify                                 # rebuild from the log and compare
agatha metrics --from 2026-10-22              # usage metrics per day (Markdown; --format json)
agatha serve --web-dir web/dist              # same; default web dir: $AGATHA_WEB_DIR or this checkout
agatha hooks install --tool claude-code       # your hooks and MCP server (per developer, see below)
agatha hooks install --tool git [--enforce]   # Agatha-Session commit trailer
agatha session start --task TASK              # or the agatha_start_session MCP tool
agatha mcp --tool claude-code                 # MCP server over stdio (started by the agent)
```

`AGATHA_HOME` overrides `~/.agatha`. The node key signs only agent and system
events; person events (team creation, key registration, roles, decisions) need
a passkey. Commands that need one make a draft (never a log event), print its
short id, four words and a URL such as `http://localhost:7340/sign#s=...`, and open
the browser when run in a terminal (its one-use entry code signs the browser in
once, for 30 days of use in every tab: later visits need no link,
docs/decisions/0160) (`--no-open` to skip). Check that the page
shows the same words before you sign (docs/decisions/0169,
`docs/spec-questions/0006`). The page
must be opened at `localhost`, not `127.0.0.1`: passkeys need a host name.

`agatha hooks install --tool claude-code [--command PATH]` writes per-developer
Claude Code config, never shared files (decision 0045). It merges the hooks into
`.claude/settings.local.json` of the clone's main checkout (Claude Code reads it
there for every worktree; git ignores it) and registers the MCP server in Claude
Code's local scope by running `claude mcp add --scope local agatha -- ...` in
that checkout (stored in `~/.claude.json` under the checkout's path). Without
the `claude` CLI on `PATH`, it prints the exact command to run. Each developer
runs it once per clone.

`agatha serve` listens on 127.0.0.1 and ::1, serves the built web app
(`cd web && pnpm build`), syncs every 60 s and runs `ingest git` + `ingest ci`
for linked repositories every 300 s (`--ingest-interval 0` disables it). After
each sync it proposes its person's queue and code-overlap dependencies, and
evaluates the close gates whose results its key sets on the tasks whose pull
requests are merged and whose CI is in (docs/decisions/0119).

Copyright (C) 2026 Luis Fuentes. Licensed under AGPL-3.0-only; see `LICENSE`.
