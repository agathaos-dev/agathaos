# 0131. Reads in a level-3 trace: Read, Grep and Glob as steps

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha session `sha256:37fc4210…` on task "T10 The future of
  agathaOS moves into Agatha" (`sha256:b0943a47…`): the gaps that the formal
  run of phase 6 acceptance criterion 5 (task B2, PR #56) exposed.

## Context

Criterion 5 asks for a level-3 trace that shows the session read no planning
files (`docs/PHASES.md`, `docs/spec-questions/`, `docs/handoff.md`, Claude
plans). At level 3 the `PostToolUse` hook recorded `step.recorded` only for
`Bash|Edit|Write|MultiEdit|NotebookEdit`. Claude Code's Read, Grep and Glob left
no step, so the trace could not show what the session read.

Recorded from Claude Code 2.1.309 (`node/tests/fixtures/claude-code/post-tool-use-reads.json`):

- Read's `tool_input.file_path` is absolute, with optional `offset` and `limit`.
- Grep's and Glob's `path` is optional and stays as given, relative to the
  payload's `cwd`. Without it they search `cwd`.
- `tool_response` holds what was read.

The node's code-overlap detection (`planning.touched_files`, decision 0117)
counts every `file` anchor of a step as a file the task touched.

## Decision

- **Matcher.** `PostToolUse` matches
  `Bash|Edit|Write|MultiEdit|NotebookEdit|Read|Grep|Glob`. It is a list of
  exact tool names.
- **What a read step holds.** At trace level 3 only, as for commands:
  - `tool`: `Read`, `Grep` or `Glob`;
  - `access: "read"`;
  - `path`: what was read or searched. Read's `file_path`; Grep's or Glob's
    `path` resolved against `cwd`, else `cwd`. It is shown relative to the
    repository root (`.` for the root). Outside the repository it is absolute,
    with the home directory as `~`, so a read of `~/.claude/plans/…` shows.
  - `pattern` for Grep and Glob, and `glob` for Grep when given;
  - `anchors`: one `file` anchor at HEAD when `path` is inside the repository
    and is not its root (a directory searched gets one too), else none.
- **Never recorded:** `tool_response`, that is what the tool returned, and
  Read's `offset` and `limit`.
- **Redaction** is the same as for commands. Every string of an agent draft
  goes through `redact_value` in the gateway and again in the emitter, so a
  token in a pattern or path becomes `[REDACTED]`.
- **Reads are not code overlap.** `touched_files` skips steps with
  `access: "read"`. Otherwise every task that reads `CLAUDE.md` or the spec
  would overlap with every other. Reads still appear in a file's History
  (decision 0109) and in the task's timeline, because they are part of the
  trace a person asked for.
- **Existing installs.** `_merge_hook` now replaces an Agatha handler that is
  under another matcher, as it already did for one with another `--command`.
  Re-running `agatha hooks install --tool claude-code` upgrades an older
  install. Until then, reads stay untraced.
- No change to the event format. `step.recorded` requires `session` and
  `anchors`. `tool`, `command` and now `access`, `path`, `pattern` and `glob`
  are node fields, documented in spec 03.

## Alternatives considered

- **Record the files Grep and Glob returned** (`tool_response.filenames`).
  These are only the matches: a Grep reads every file under its path, and in
  `content` mode `filenames` is empty. Path, glob and pattern define what was
  read. The result list can also be long.
- **Skip reads outside the repository**, as edits outside it are skipped.
  Then a read of a Claude plan would leave no trace, which is exactly what
  criterion 5 must show. Showing the home directory as `~` keeps the person's
  user name out of the log.
- **Mark reads by tool name in `touched_files`.** That ties the node to Claude
  Code's tool names. `access: "read"` holds for any agent tool that records
  reads.
- **Anchor the repository root for a search with no path.** A `file` anchor
  on `.` matches no file's History and adds nothing that `path` does not
  already say.

## Consequences

- A level-3 trace now shows what a session read, inside the repository and
  in the home directory, so criterion 5's "no read of planning files" can be
  checked from the log.
- Level-3 sessions emit many more steps: one per Read, Grep and Glob.
- Installs made before this change trace no reads until `agatha hooks install
  --tool claude-code` runs again.
- Reads by Bash (`cat`, `grep`, `sed`) show only as the redacted command, not
  as read steps.
