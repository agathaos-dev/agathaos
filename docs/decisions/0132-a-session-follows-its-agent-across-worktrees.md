# 0132. Sessions and worktrees: a warning in the main checkout, and a session that follows its agent

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha session `sha256:37fc4210…` on task "T10 The future of
  agathaOS moves into Agatha" (`sha256:b0943a47…`): the gaps that the formal
  run of phase 6 acceptance criterion 5 (task B2, PR #56) exposed. The task's
  instructions asked for the warning, and for the lookup only if it is small
  and clearly correct.

## Context

The B2 session called `agatha_start_session` from the main checkout (its chat
opened there, on `main`), then created a worktree and worked in it. Its agent
file (`.agatha/agents/<Claude Code session id>.json`, decision 0052) stayed in
the main checkout. In the worktree, the `PostToolUse` hook and the git
`prepare-commit-msg` hook looked only in the worktree's `.agatha/agents/` and
found no session. The trace recorded one step, and the first commit had no
`Agatha-Session` trailer.

The agent key is Claude Code's session id. Claude Code generates it per
conversation, and it is the same in the payload of every hook and in
`CLAUDE_CODE_SESSION_ID` of the agent's Bash commands, wherever their working
directory is.

## Decision

- **A warning where sessions should not start.** When the repository is the
  main checkout of its clone (its git directory is the common one) and its
  branch is the default branch, the agent is told to "Work in a worktree: open
  the chat with a worktree, or create one before starting." The default branch
  is `origin/HEAD`'s branch when the clone knows it, else `main` or `master`.
  - `agatha_start_session` adds `warning` to its answer. The session still
    starts.
  - The SessionStart hook appends the warning to its offer, or to its list of
    open tasks, when no session is current.
  - A linked worktree, another branch, or a detached HEAD gets no warning.
- **The session follows its agent within the clone.** `session._find` looks for
  the agent's record in its checkout first. If there is none, it looks in the
  other checkouts of the same clone (`git worktree list`). It takes the record
  only when exactly one other checkout holds it (own file or alias). The record
  stays where the session started. Reads, updates, `clear_current` and
  `forget_agent` act on it there, so the hooks, the trailer, `agatha session`
  and `SessionEnd` in a worktree reach the session started in the main
  checkout, and its end removes the record.
  - It is small: one fallback in one lookup function, plus `repos.checkouts`.
  - It is correct for one reason: a Claude Code session id names one
    conversation, so the same key in another checkout of the clone is the same
    agent. No agent ever reads another agent's record, nor the checkout's
    `current-session` (unchanged).
  - Two records of one key in two other checkouts give none. The lookup never
    guesses. Its own updates never create a second record, because they reach
    the first one.
- **Not covered:** after `/clear`, `link_after_clear` and `session_of_process`
  still scan the current checkout only. An agent that moved and then cleared
  keeps its session in the MCP server (its spawn id) but not in hooks, as
  before this change.

## Alternatives considered

- **Warning only.** It fixes the docs path, but a session that already started
  in the main checkout still loses its trace in the worktree.
- **Refuse to start in the main checkout on its default branch.** That blocks
  people's terminals and repositories worked on without worktrees. The
  instructions asked for a warning.
- **Move the record into the worktree when the agent shows up there.** Moving
  needs a write in a hook that only reads. If two hooks run at once, both may
  move it. Leaving it where it started needs neither.
- **Search all records of the clone by `CLAUDE_PID`.** The pid is shared after
  `/clear`, but it is reused across process lifetimes. The session id is the
  identity already signed off in decision 0052 (Agatha decision 40b80c99).

## Consequences

- An agent that starts in the main checkout on the default branch is told to
  move to a worktree, and if it moves anyway its hooks and commits keep the
  session.
- Each lookup that misses in the current checkout runs `git worktree list`
  once.
- After `/clear`, an agent that moved still loses its session in hooks (see
  "Not covered").
