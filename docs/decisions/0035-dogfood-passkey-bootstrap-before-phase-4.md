# 0035. Bring the minimal passkey flow forward from phase 4 to dogfood Agatha

- Status: Accepted
- Date: 2026-10-22
- Source: Luis Fuentes, approved dogfooding plan (Block A); built on branch `dogfood/passkey-bootstrap`

## Context

Phases 0–3 (milestone H1) are on `main`, but no real person can create a team:
every person event needs a passkey (CLAUDE.md, invariant 4), the
`/webauthn/*` routes answered 501, `agatha team create` exited 3 and the node
served no web page. Only tests signed person events, with a software
authenticator.

Luis wants to use Agatha on the `agathaOS` repository itself, with Claude Code,
for two weeks while the rest of phase 4 is built, so that phase 4 is built
inside Agatha: sessions recorded, commits with `Agatha-Session`, tasks closed
by ingestion, decisions signed with Touch ID. `CLAUDE.md` says to work only on
the current phase; this record is the exception.

## Decision

Bring forward from phase 4 only what lets one person found a team and sign
person events from the terminal:

- person drafts built by the node, signed in a minimal web page (Register and
  Sign) with a passkey (WebAuthn ES256, RP ID `localhost`);
- the WebAuthn routes of the node API, a team-less bootstrap for
  `team.created`, the config reloaded while serving, the web app served by
  `agatha serve`;
- CLI commands that make drafts (`team create`, `key register --node`,
  `initiative create`, `task create [--from-proposal]`, `decision sign|reject`,
  `role grant`, `sign`);
- periodic ingestion in `serve` (decision 0037), so tasks advance without
  manual `ingest` runs;
- i18n seed (en, es, pt-BR) for every string of those pages;
- a Playwright test with Chromium's virtual authenticator, the phase 4
  criterion's tooling.

Phase 4 still owns the inbox (`GET /inbox` stays 501), the Decision and Task
views, supersession in the UI, signals and conflicts in the inbox, multi-person
teams (`person.added` and other people's keys from the web), and packaging the
web app in the wheel (phase 7).

## Alternatives considered

- Wait for phase 4: no dogfooding before phase 4 ends; phase 4 is then built
  without the tool it is for.
- A temporary CLI flag that signs person events with a key on disk: breaks
  invariant 4, the one property Agatha cannot give up; ruled out.
- Hardware-key signing from the terminal (`libfido2`): a native dependency and
  a different code path from the browser flow phase 4 needs anyway.

## Consequences

- Real person events exist from now on; their format is the one already
  pinned by spec questions 0001 and 0002, so no spec change is needed.
- Phase 4 starts from working drafts, passkey routes and pages; its PRs extend
  them (inbox, views) instead of starting the flow.
- The web flow adds a local attack surface (spec question 0006).
