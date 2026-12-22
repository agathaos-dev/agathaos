# 0158. One sync at a time per log clone, and recovery of a cut round

- Status: Accepted
- Date: 2026-10-30
- Source: Agatha task "Sync recovers when an event file is staged but not
  committed in the log checkout" (`sha256:d41ef801…`), session
  `sha256:33801089…`; signal `8eb30dda`.

## Context

On 2026-10-30 every `agatha sync` on n_example_mac failed: the tm_example log
clone had a `gate.evaluated` file staged and never committed, and
`git pull --rebase` refuses to run with a dirty index.

Cause. A round wrote new event files, then ran `git add` and `git commit` as
two git processes. Nothing kept two rounds on the same clone apart: `agatha
serve` syncs every minute and the CLI (`agatha sync`, a join, a team founded)
syncs on demand, each in its own process. When the other process holds
`.git/index.lock` at that moment, `git commit` fails ("Unable to create
index.lock"), the round raises `SyncError` and the file stays staged. A process
killed between the two commands leaves the same state. Which of the two
happened on n_example_mac is not recorded (serve logs only the failed round); both
are fixed here. Nothing undid it: later
rounds commit only the files they write themselves, and the file was already in
the clone, so no round committed it and every `pull --rebase` failed.
`test_an_event_file_left_staged_is_committed_by_the_next_sync` reproduces it by
holding the index lock at the commit, as the other process did.

## Decision

- **One writer per clone.** `TeamNode.sync` holds an exclusive `flock` on
  `<team>/log.lock`, next to the clone, for the whole round (events and the
  content branch). Other rounds wait, in any process. Emitting events does not
  touch the clone, so it never waits.
- **Recovery before the pull.** A round first reads `git status`. Event files
  that are staged (`A `) or untracked (`??`) are committed with the usual
  message, `agatha: N events from <node>`, when the node verifies each one: its
  name is `event_path` of its id, and its bytes are exactly
  `event_file_bytes` of a valid stored event (an unknown file is appended to the
  store first, like an import, so it is kept and flagged if invalid). Any other
  change (a modified or deleted tracked file, a file outside `events/`, a
  misnamed or invalid event file, a staged file edited after staging) stops the
  sync with `SyncError`, naming every file. Nothing is reverted or deleted.
- **Commits name their files.** A round commits only the paths it wrote or
  recovered, not all of `events/`. A stray local file under `events/` is
  therefore no longer pushed: misnamed files are still reported when they come
  from the remote.

## Alternatives considered

- **Reset the index or stash the changes.** Simpler, but a reset leaves the
  files untracked, where no later round commits them, a stash hides them, and
  both touch files the node did not write.
- **`git commit -- <paths>` in one command.** Removes the window between add and
  commit but not the concurrent writer: a pull of one process can still run
  between another's write and commit.
- **A lock with a timeout.** git commands have none either; a stuck round is
  visible in `serve`'s log, and the CLI can be interrupted.

## Consequences

- A sync cut between `git add` and `git commit` heals on the next round, with
  no hand edits in the clone.
- A round waits while another process syncs the same clone; `serve` and the
  CLI never write it at once.
- A change the node did not make (a hand edit, a stray file such as
  `.DS_Store` under `events/` unless git ignores it) stops every sync until a
  person resolves it; the error names the files.
- A stale `.git/index.lock` left by a killed git process is not removed: the
  sync fails with git's message naming it.
