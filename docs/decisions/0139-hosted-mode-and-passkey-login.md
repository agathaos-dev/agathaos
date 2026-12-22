# 0139. Hosted mode and passkey login

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha task "Multi-person node mode and passkey login"
  (`sha256:90f0d2ad…`), session `sha256:af2d2798…`. Builds on the signed hosting
  decisions: the source-of-truth decision (the server is one more node), the server-identity decision (a service person) and
  the WebAuthn-origins decision (origins added with `team.origin_added`, decision 0137).

## Context

- **A node acted for one person.** Drafts, the inbox, signing and passkeys
  all used the config's `teams.<team>.person`. A web session came from a
  one-use code the CLI prints, which a person on a server has no terminal for.
- **The brief asks for** a config flag for hosted mode, per-person drafts,
  inbox and signing, per-person credential maps reusing the learning from
  the log (#55), a passkey login with a secure cookie, and unchanged local
  nodes.

## Decision

- **Config table `[hosted] origin`.** Its presence is hosted mode. The
  origin is where people sign in and where every ceremony runs. It must be
  one of each team's WebAuthn origins (409 otherwise).
- **Login is a usernameless WebAuthn authentication.** The options list no
  credential. The assertion is checked against every registered, unrevoked
  presence key of the team, and the key that verifies names the person, who
  must hold a role in the team. A login signs no event, so the node checks it itself
  (`webauthn.verify_login`), not core: invariant 1 covers events.
- **The login cookie** is `agatha_login`: HttpOnly, SameSite=Strict, Path=/,
  Secure on https, 12 hours, kept in memory by `agatha serve`. Writes that
  carry it must send `Origin` equal to the hosted origin.
- **Who a request acts for** is the signed-in person, or the node's person
  with the API token. A hosted node grants loopback nothing, because a reverse
  proxy on the same machine connects from loopback. It opens no web session
  from a code.
- **Credential maps per person.** The map was already keyed by credential id
  with a person. A login learns the credential (decision 0130 learns it at the
  first signature) and never remaps a credential id held for another key.
- **Draft chains per person, everywhere.** A draft chains to the previous
  unsigned draft of its own person, so on a hosted node one person's drafts
  never block another's. On a local node every draft has the node's person,
  so nothing changes there.
- **Content for readers only.** A signed-in person sees decrypted briefs,
  rationale and summaries only when they hold a reader role (admin, decider,
  dev, observer) in the team scope. The server's key reads whatever an
  observer reads, so the node withholds plaintext from anyone else.
- **First passkey at the hosted origin.** It comes through a key request
  (decision 0129) issued on the server for any person (`agatha key request
  --presence --person P`). An admin registers it with a passkey that already
  works. `agatha team origin --add` drafts the `team.origin_added` that opens
  the origin.

## Alternatives considered

- **Username first (type the person id, then list their passkeys).** Another
  step, and it reveals which person ids exist. The usernameless check costs
  one ECDSA verification per presence key of the team.
- **Person id in the WebAuthn user handle.** Passkeys already registered use
  random user ids, so the handle cannot name the person.
- **A bearer token in sessionStorage, as code sessions do.** Readable by any
  script on the page. The cookie is not, and SameSite=Strict with the Origin
  check covers cross-site writes.
- **Keeping one draft chain per team.** Then a person's unsigned draft
  blocks every other person's signatures on a hosted node.
- **Decrypting content for any signed-in person.** A `client` would then read
  what decision 0048 keeps from them.

## Consequences

- One node serves a team's persons at `https://app.<domain>`. Restarting
  `agatha serve` signs everybody out.
- Persons who hold a reader role only in an initiative scope see no
  plaintext on a hosted node yet. Per-scope checks need a viewer in `Content`.
- Binding beyond loopback, the Docker image and Caddy belong to the server package.
