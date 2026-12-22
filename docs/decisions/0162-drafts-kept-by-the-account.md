# 0162. Drafts kept by the person's hosted account

- Status: Accepted
- Date: 2026-10-30
- Source: Agatha task "Drafts follow the person: sign on any device what
  was drafted on another" (`sha256:4940e9a0…`), session `sha256:3224deb2…`.
  Implements decision `bc23c925…` (alternative 1: a person's drafts are kept
  by their account on the hosted server, encrypted, per-person chain as 0139,
  signable from any device one by one or in a batch). It replaces `44f7f0aa…`,
  signed by mistake with its third alternative (replicate drafts through the
  log repository), which was not built. Number 0162, not 0161, because phase 15 task 12
  and phase 15 task 13 ran in parallel.

## Context

A draft lived on the node that built it (0036). An agent on the maintainer's laptop
drafts a decision; the hosted page could not sign it, and the laptop's Sign page
showed "Signed at another address" with a link to a page that did not have the
draft. Drafts are unsigned and outside the log, so where they are kept changes
no log invariant.

## Decision

- **The account is the hosted node's draft store.** A draft pushed there is a
  draft of its person like those made on the hosted page: same per-person chain
  (0139), same signing and batch routes (0113), same discard and rebuild (0036).
  Its body is the one the node built, so its id and short id do not change.
- **A node pushes with its node key.** `POST /api/t/{team}/account/drafts`
  carries the bodies; `DELETE /api/t/{team}/account/drafts/{id}` discards. Both
  carry the relay's `Agatha-Node` header (record 0144) over a message that adds
  the body's SHA-256, by a registered, unrevoked node key of a person who holds
  a role in the team; the drafts must be that person's, unsigned, and pass
  core's data checks, or the whole push is refused. Only a hosted node answers.
- **The node mirrors the account's chain.** `agatha_node.account.sync` (run by
  `agatha serve` after each git sync, or `agatha account sync`) pushes the
  person's drafts not yet kept, then makes the node's drafts of that person the
  account's chain, in its order, with `kept_by` set: drafts signed or discarded
  there leave, drafts made there or on another node arrive, so a new draft on
  the node chains after all of them. A draft whose event the node stores is
  dropped first. Discarding a kept draft on the node discards it at the
  account (502 when it cannot be reached; the draft stays).
- **Sealed at rest.** On a hosted node every person draft file holds its body
  sealed with AES-256-GCM under HKDF-SHA256 of the node's drafts key
  (`keys/drafts.key`, 32 random bytes, mode 0600) with info naming the team and
  person; the AAD names the team, person and sequence number. Unsealed files
  written before stay readable. The server reads them for the signed-in person
  only, as it reads content for its readers (the server-identity decision).
- **The local page** shows a draft kept by an account at another origin under
  "Kept by your account", with a link to sign it there, instead of the dead
  end. A node without an account keeps its drafts as before.

## Alternatives considered

- **Encrypting drafts for the person's own encryption key.** The hosted page
  could then not show or sign them: the private key stays on the person's node.
- **A separate store of "account drafts" beside the node's drafts.** Two chains
  per person on the server, and every signing and batch route would need a
  second source; the node's draft store already holds per-person chains.
- **Pushing once and forgetting.** The node would chain new drafts to nothing
  while older ones wait at the account, so a batch could not sign them in
  order; mirroring keeps one chain on every device.
- **Account session credentials on the node.** A node has no browser session;
  its node key is already registered for its person and checked by the relay.

## Consequences

- An agent's draft on the laptop is signed from the phone or the hosted page,
  alone or in a batch, and the signed event reaches the laptop through the log.
- The hosted node holds every person's pending drafts; a backup holds them
  sealed, and the drafts key must be backed up with the node home.
- A draft's separable content (a brief, a rationale) is read on the hosted
  page once its ciphertext reaches the server through the `content` branch.
- A signed push replayed within five minutes may bring back a draft discarded
  at the account meanwhile; it can be discarded again and never signs itself.
- Left for later: pushing right after a draft is made (the next sync loop does
  it today); a drafts key held outside the node home.
