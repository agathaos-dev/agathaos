# 0045. Per-developer Claude Code hooks and MCP registration

- Status: Accepted
- Date: 2026-10-22
- Source: the maintainer, resolution 10 of 2026-10-22 (hooks in
  `.claude/settings.local.json`, MCP in Claude Code's local scope); the details
  below come from the "Per-developer hooks" session, for review in the PR

## Context

Decision 0034 made `agatha hooks install --tool claude-code` write the hooks to
`.claude/settings.json` and the MCP server to `.mcp.json`, meant to be
committed. In this repository both files hold the absolute path of the maintainer's
checkout, so they work on that machine only (phase 3 report, open question 3).

Claude Code documentation, read on 2026-10-22 (local CLI 2.1.292):

- Settings (https://code.claude.com/docs/en/settings): `.claude/settings.local.json`
  is "Project local", applies over `.claude/settings.json`, and must be added to
  `.gitignore` by hand when Claude Code did not create it. In a git repository
  Claude Code reads it at the repository root; in a worktree, at the main
  checkout's root (since v2.1.211).
- Worktrees (https://code.claude.com/docs/en/worktrees): a desktop worktree
  session reads settings, hooks and `.mcp.json` from the main checkout's root;
  hook commands run there and the payload's `cwd` is the worktree.
- Hooks (https://code.claude.com/docs/en/hooks): hook entries merge across
  settings levels, and the same handler defined in more than one settings file
  runs once.
- MCP (https://code.claude.com/docs/en/mcp): local scope is the default, private
  to the developer, stored in `~/.claude.json` under the project's path; it
  takes precedence over project scope (`.mcp.json`) and the whole entry is used.
  Syntax: `claude mcp add [options] <name> -- <command> [args...]`.

Recorded with the CLI 2.1.292 in an empty `CLAUDE_CONFIG_DIR`
(`node/tests/fixtures/claude-code/mcp-cli.json`): `add` of a name that exists
exits 1; `remove --scope local` of a missing name exits 1; `add` run in a
linked worktree is stored under the main checkout's path.

## Decision

`agatha hooks install --tool claude-code [--command C]` writes per-developer
config only, in the clone's main checkout (the first entry of `git worktree
list --porcelain`; the given worktree when the main one is bare):

- It merges the four hooks into `.claude/settings.local.json`. Other keys and
  handlers stay. Agatha handlers from an earlier install with another
  `--command` (commands ending in `hook claude-code <Event>`) are replaced, so
  no hook runs twice. If git does not already
  ignore that file, it appends `/.claude/settings.local.json` to the clone's
  `info/exclude`.
- With `claude` on `PATH`, it runs `claude mcp remove --scope local agatha`
  (a missing entry is fine) and then `claude mcp add --scope local agatha -- C
  mcp --tool claude-code` in the main checkout. A failed `add` exits 1 with
  Claude Code's message and the command. Without `claude`, it prints `cd <main
  checkout> && claude mcp add ...` and exits 0. Agatha never reads or writes
  `~/.claude.json`.
- It never writes `.claude/settings.json` or `.mcp.json`.

This repository stops committing `.claude/settings.json` and `.mcp.json`
(they held only Agatha's entries), and `.gitignore` covers
`.claude/settings.local.json`. This supersedes the install bullet of decision
0034.

## Alternatives considered

- Keep the committed files with `agatha` on `PATH`: every developer would need
  the same install layout, and the hooks would run for anyone who opens the
  repository, Agatha node or not.
- Edit `~/.claude.json` directly: it is Claude Code's own file, with its own
  backups and format; the `claude` CLI is the documented way to change it.
- `claude mcp add-json`: same result, but the printed command would need JSON
  inside shell quoting; `add -- <command> <args>` is the documented stdio form.
- Write `.claude/settings.local.json` in the given worktree: Claude Code reads
  the main checkout's file for worktrees, so it would be ignored and lost with
  the worktree.
- Rely on Claude Code's global git excludes: Claude Code adds its entry only
  when it writes the file itself, so a file created by `agatha` could show up
  as untracked.
- Skip `remove` when `claude mcp get agatha` shows the same entry: that output
  is meant for people; remove then add is idempotent and replaces a stale path.

## Consequences

- Each developer runs `agatha hooks install --tool claude-code` once per clone,
  and again after moving it. A clone that pulls the commit removing the shared
  files has no Agatha hooks or MCP server until then; the setup runbook says
  so.
- A developer who still has the old shared files gets no duplicates: identical
  hook handlers run once, and the local MCP entry wins over `.mcp.json`.
- Tests never run the real CLI: a fake `claude` replays the recorded fixture,
  and node tests set `CLAUDE_CONFIG_DIR` and `XDG_CONFIG_HOME` (git's default
  excludes file) to temporary directories.
- Not addressed here: the MCP server runs with the main checkout as its working
  directory, so `agatha_start_session` called from a worktree session writes
  `.agatha/current-session` into the main checkout (found in use on
  2026-10-22).
