# 0006. A local process impersonating the signing page

- Status: Open in Agatha. Proposed to Luis on 2026-10-27 (phase 6 T10) as
  decision `sha256:43e9fa3614b347c3cd5f779d01aa65111512a0580f4d774eed773684e6d4f2e5`,
  alternative 0 recommended. The answer is recorded there; this file is
  frozen (see the README).
  Accepted as a risk for dogfooding by Luis Fuentes on 2026-10-22, to be
  resolved in the phase 7 threat model (`docs/dogfood/risks.md`, R1).
- Found in: dogfood Block A (passkey bootstrap, docs/decisions/0036)
- Pinned by: `node/tests/test_cli_drafts.py`, `node/tests/test_e2e_passkey.py` (the CLI and the page show the same short id)

## Risk

The signing page is served by the node at `http://localhost:7340`, and passkeys
are scoped to the RP ID `localhost`. WebAuthn binds an assertion to the origin
(`clientDataJSON.origin`, checked by core against the team's
`webauthn_origins`) and the RP ID, not to the process that serves the page.

Any local process can listen on port 7340 while `agatha serve` is stopped. An
agent running on the person's machine (Claude Code, Codex, or anything they
start) could do so and serve a page that asks for a signature of its own event,
for example a `role.granted admin` to another person or a `decision.signed` it
wants. The origin would be the expected `http://localhost:7340`, the RP ID
`localhost`, and the person's Touch ID would produce a valid assertion over the
impostor's challenge. The resulting event is valid and authority comes from the
person's roles. The port does not help: the origin includes it, and the
impostor uses the same one.

Two weaker variants:

- With `serve` running, an agent can still create drafts (the CLI and the draft
  files are on the same machine). The page shows every draft with its readable
  summary; a person who signs without reading signs the agent's draft.
- DNS rebinding: a web page whose host resolves to 127.0.0.1 can read the
  node's state from loopback without a token (phase 2 behavior). It cannot reach
  drafts or passkey routes: they need the API token or a web session from a
  one-use code, which it cannot see.

## Mitigation now

- The CLI prints the draft's short id (first 8 hex digits of the event id) and
  the page shows it prominently; the person signs only when they match. This
  catches mistakes and an impostor that shows its own event honestly. It does
  not stop a malicious process: it can read the draft in `~/.agatha`, display
  its short id and summary, and still ask the authenticator to sign the
  challenge of another event. The authenticator signs an opaque challenge and
  shows only the RP and the user name, so nothing in the browser can prove to
  the person which event they sign.
- Signing happens only while the person is at the keyboard (UP and UV on every
  assertion): an impostor needs the person to start a signing they expect.
- Drafts are signed in the order they were made and the page lists what each
  grants or decides in plain words.
- The page never receives the API token; the one-use code in the URL fragment
  gives only draft and passkey access for one hour.
- Responses forbid framing (`frame-ancestors 'none'`), so another site cannot
  overlay the page.
- `agatha serve` refuses to start when another process holds 127.0.0.1 or ::1
  at its port (a browser trying ::1 first would reach it), and the CLI warns
  when the two addresses answer as different nodes or nothing answers.
- After signing, `agatha state` (or the phase 4 inbox) shows what entered the
  log; an unexpected event can be answered (`role.revoked`, `key.revoked`,
  `decision.superseded`), not deleted.

## Options for the threat model (phase 7)

1. Bind the port with a long-lived service (launchd) so it is never free;
   detect a foreign listener before printing URLs.
2. A per-node secret shown by the CLI and the genuine page (a "security phrase")
   that an impostor cannot know without reading `~/.agatha`, which a same-user
   agent can, so this only raises the bar.
3. Show the full event (type, data, id) in the authenticator prompt: platform
   authenticators show the RP and user name only; WebAuthn has no transaction
   confirmation in browsers today.
4. Out-of-band confirmation on another device (phone passkey via hybrid
   transport) for high-impact types (`role.*`, `key.*`, `decision.superseded`).
5. Run agents as another OS user, so they cannot bind the port first or read
   the node's files.

## Proposed SPEC wording

None for the event format: the risk is in the node and the client. Phase 7
(hosted mode and security) should list it in the threat model and choose among
the options above.
