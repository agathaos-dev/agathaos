# 0048. Session summaries on the node: capture, trace levels, key choice and the content round

- Status: Accepted
- Date: 2026-10-22
- Source: implementation of decision 0047 ("Session summaries" session, Agatha
  task `sha256:559af4f9c5e69046b5b3edacd2b2ee0b8e3826dca4dcc6307ba73784a1805b45`).
  Design reviewed by the maintainer in `docs/spec-questions/0008-separable-content-keys.md`
  before 0047 was signed. Questions 1 and 2 of that file are still open.

## Context

Decision 0047 fixes the formats. The node still had to decide how a summary is
captured, when it is recorded, which key it uses, and when content is synced
and purged. None of this changes events or the projection.

## Decision

- **Capture.** `agatha_end_session(summary="")` (MCP) and `agatha session end
  --summary TEXT | --summary-file PATH` (CLI). The `SessionStart` context asks
  the agent to end with a summary. The `SessionEnd` hook still ends an open
  session without a summary (resolution 8).
- **Order.** The summary is redacted with the gateway's rules, then encrypted
  in the calling process, which writes the blob to the local content store.
  Only then is `session.ended` sent, with `content`. The daemon, or the outbox
  when the daemon is down, sees only hash, cipher and key scope.
- **When it is recorded.** At trace levels 2 and 3. Level 1 records no free
  text. It is not recorded when this node has no registered encryption key, or
  when the person reads nothing in the task's initiative. In every case the
  session still ends, and the tool or CLI says why the summary was not
  recorded.
- **Key choice.** For new content in a scope, the node takes the smallest
  `key_scope` that meets all of these conditions:
  - it is not suppressed;
  - every wrap record is signed by a current reader's unrevoked node key;
  - every recipient is a current reader's unrevoked encryption key;
  - the node can open its own record;
  - it holds fewer than 2^20 blobs.

  If none qualifies, the node creates a new key.
- **Reading.** `agatha_task_context` adds `summary` to each session that has
  content:
  - `{"state": "available", "text": ...}`;
  - `{"state": "suppressed"}`;
  - `{"state": "unavailable", "reason": "no_key" | "no_ciphertext" | "invalid"}`.

  To read old content, a wrap record only has to be signed by a registered node
  key, revoked or not.
- **Content round.** `TeamNode.sync` runs it after the event sync, so
  suppressions are known first:
  1. remove suppressed scopes from the local store;
  2. fetch `content` and merge it with the local store;
  3. wrap every key the node can open for readers that lack a record;
  4. push a parentless commit with `--force-with-lease`, retrying up to five
     times;
  5. once per new suppression, expire reflogs and run `git gc --prune=now`.

  The store only deletes files that were in the snapshot it merged from, so a
  summary sealed by another process during a round is kept.
- **Keys at rest.** `keys/<node>.x25519` (0600) is created on first use with an
  exclusive link, so two processes never create two keys.

## Alternatives considered

- Encrypt in the daemon: with the daemon down, the plaintext would wait in
  `.agatha/outbox/` inside the code repository.
- Take the summary from the transcript in the `SessionEnd` hook: that is
  heuristic, and it often never runs in long-lived desktop sessions.
- Rewrap only the keys still usable for new content: newcomers would then miss
  past summaries of their initiatives.

## Consequences

- A summary depends on the agent calling `agatha_end_session` with one.
- `content status` is the place to check what a node holds after a suppression.
- Questions 1 (`client` readers) and 2 (trace levels) of spec question 0008 may
  change the reader roles and levels. Both are constants in
  `agatha_node.content`.
