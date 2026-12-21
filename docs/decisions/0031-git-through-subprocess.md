# 0031. Git through subprocess; log sync protocol details

- Status: Accepted
- Date: 2026-10-22
- Source: phase 2 worker session (MVP run authorized by Luis Fuentes); listed in the phase 2 report for review

## Context

The node clones the team log repository, pulls, commits event files and pushes
(`docs/specs/02-node.md`, "Sync over git"), and reads commits and trailers from
linked repositories. Developers already have git with their credentials and
remotes configured.

## Decision

Run the `git` executable with `subprocess` (no shell, argument lists, `LC_ALL=C`,
no prompts: `GIT_TERMINAL_PROMPT=0`). The log uses branch `main`. Node commits
set their own identity (`agatha <node>` / `<node>@agatha.invalid`) and
`commit.gpgsign=false` per command, so global git config does not change log
commits. Sync: `git pull --rebase` (skipped while the remote has no `main`),
import new files under `events/` (a file whose name is not the id of its
content is reported as misnamed and not imported; it stays in the log, so
nothing is dropped), write stored valid events missing from the clone, commit
`agatha: N events from <node>`, push; on a rejected push, pull and retry (five
attempts). Pending events stay local until they become valid, so a forged
pending copy cannot take the file name of a real event; invalid events stay in
the local store and are not pushed. Imported paths are kept in the node table
`node_log_files` so each file is read once. Trailers are read with `git log --format=%(trailers:key=...)`.

## Alternatives considered

- GitPython / pygit2 / dulwich: an extra dependency (pygit2 with native libgit2)
  and their own credential handling, for a few porcelain commands.

## Consequences

The node needs git on PATH (2.32 or later for the trailer format options used).
Tests use bare repositories on disk as remotes.
