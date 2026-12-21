# 0129. A first passkey on your own node: key requests and fingerprints

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha session `sha256:83a6aaea…` on task "B1 Sign from your own
  node" (`sha256:97e8539e…`) of the initiative "Pilot: a second developer
  works on agathaOS from their own machine".

## Context

- **An invitation works only on the admin's computer.** Decision 0066's
  invitation link, `<origin>/invite#c=<code>`, opens the admin's own node. Its
  code lives in the admin's home. The newcomer creates a passkey there, on a
  security key, and the admin's node drafts its `key.registered`.
- **The newcomer's own node cannot start.** A team registration needs
  `person_actions`, and so an existing passkey of the newcomer, which a first
  passkey cannot have. The log holds the key id and the public key, never the
  credential id (decision 0036). So a passkey created elsewhere is unknown to
  the newcomer's node, and nothing on it can sign.
- **`team join --person` checks nothing.** A wrong or missing person is found
  only when the first signature fails.
- **No spec change is needed.** The catalog already lets an admin register
  another person's presence key (spec section 9).

## Decision

- **`agatha key request --presence [--new] [--team] [--port] [--open]`**, on
  the newcomer's node:
  - It prints `<origin>/invite#c=<code>`, an invitation of this node's person
    to themselves (`access.Invitation.request`). The invite page exchanges the
    code as for any invitation, once.
  - The options are those of a passkey of one's own: no
    `authenticatorAttachment` (platform or security key: it is their machine),
    and `excludeCredentials` lists the person's credentials on this node.
  - `verify_registration` checks the response against the team's
    `webauthn_origins` (as for every passkey). The credential goes into the
    credential map. Nothing is drafted.
  - The person need not be in the log yet: the admin may add them together
    with the key.
  - The page then shows the **request token** and its **fingerprint**. Run
    again, the command prints them for every passkey of the person in the map
    whose key is not in the log. `--new` creates another passkey.
  - If the log already holds a passkey of the person, the command says so and
    stops: decision 0130 lets this node learn that passkey.
- **The token** is `agatha-key-request.v1.` followed by the base64url of the
  canonical JSON (core's `canonical_bytes`) of `{team, person, key,
  public_key}`: the data of the `key.registered` to sign. Whitespace is
  ignored when reading it, so a token wrapped by a chat window still works.
- **The fingerprint** is the first 80 bits of SHA-256(`agatha-node:key-request:`
  followed by the same canonical JSON), as five groups of four hex digits.
- **`agatha key register --presence --person P --request TOKEN`**, on the
  admin's node:
  - It checks the token: the format; a person id; a key id of that person
    (`k_<name>_<8 hex>`); an uncompressed P-256 point; this team; the
    `--person` given.
  - The key id must not be registered for anything else. If the same passkey is
    registered already, the command says so.
  - P must be in the log, or added by a `person.added` draft of this node's
    person. The signer must be allowed to register it: core's `person_actions`
    for a member, `team_actions` (admin) for a person being added.
  - It prints the fingerprint, says to compare it out loud, and drafts
    `key.registered {key, key_class: presence, person: P, public_key}` with the
    admin as actor. Run again, it shows the waiting draft.
- **The Sign page shows the fingerprint** of every presence `key.registered`
  draft (`drafts.context`), under its warning, with "compare it out loud".
- **One signature per access event.** The brief asked for the admin's
  `person.added`, `role.granted` and `key.registered`, and the newcomer's node
  and encryption keys, to be signed "in one batch". SPEC section 3 excludes
  `person.added`, `key.*` and `role.*` from batch signatures (decision 0106).
  So each is signed alone. Luis signed Agatha decision `sha256:740c4c76…` with
  alternative 0: the rule stays, and access events are signed one at a time.
- **`agatha key register --node --encryption`** drafts both keys of the node at
  once. It prints one Sign page link, where they are signed one after the other.
- **`team join` checks the person.** It warns, on stderr, when the person is
  not in the log, holds no role or has no passkey. Then it prints the next
  steps: `key request --presence`, then `key register --node --encryption`.
- **`team create --origin` is repeatable**, so a team can list several web
  origins. Used by the multi-node tests (one port per node), and by teams whose
  members serve on different ports.

### Trust model

- **The token carries only a public key, and nothing in it is secret.** Anyone
  can make a token, for any person, with a key of their own.
- **The fingerprint comparison is what proves the token came from the
  newcomer.** The admin and the newcomer read the fingerprint to each other
  over a channel where the admin recognizes the person: a call, a video, in
  person. A chat message that also carried the token proves nothing. Matching
  fingerprints mean the admin's node drafts exactly the key that the
  newcomer's node holds the credential of. A forger would need a key whose
  fingerprint matches a chosen one: a second preimage of 80 bits.
- **The registration response is not shipped.** Attestation is `none`
  (decision 0036), so nothing in it is signed, and it proves nothing the
  newcomer's node did not check already. That node checks the origin, the RP
  ID hash, the UP and UV flags and that the attested key is the one sent.
- **What remains** is recorded as risk R4 in `docs/dogfood/risks.md`. An admin
  may sign without comparing; the CLI, the Sign page and the runbook all say to
  compare. A compromised newcomer machine holds the key in any case.

## Alternatives considered

- **Proof of possession in the token**: an assertion over its fields, from the
  new passkey. It proves that the sender holds the key, not who the sender is,
  so the fingerprint is still needed. It costs a second prompt and a longer
  token.
- **Ship the attestation in the token** so the admin's node checks it again:
  with attestation `none`, this adds no proof, and the token grows threefold.
- **Put the credential id in the token**: the admin's node has no use for it,
  and decision 0036 keeps it with the person's own nodes.
- **An invitation link that reaches the admin's node from the newcomer's
  machine**: it needs a listener beyond loopback, which is risk R1 and spec
  question 0006.
- **The newcomer's node drafts the `key.registered`, and the admin signs it
  there**: a node makes drafts only for its own person, and drafts do not move
  between nodes.
- **Words instead of hex for the fingerprint**: easier to read out, but it
  needs a word list in three languages. Left for later.

## Consequences

- A newcomer works from their own machine from their first passkey. The steps
  are: join, request, compare, then register the node and encryption keys.
- The Settings "Limits today" note, `docs/dogfood/setup.md` ("Another person")
  and decision 0066 ("Limits") point here.
- Covered by `node/tests/test_key_requests.py` (token, request, registration,
  refusals, `team join`), `web/src/InvitePage.test.tsx` and
  `web/src/SignPage.test.tsx`, and the two-node browser test
  `node/tests/test_e2e_own_node.py`.
