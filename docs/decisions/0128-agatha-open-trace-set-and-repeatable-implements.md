# 0128. `agatha open`, `agatha trace set` and a repeatable `--implements`

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha session `sha256:fcfa9a34…` on task "The future of
  agathaOS moves into Agatha" (`sha256:b0943a47…`), part 1: CLI gaps the task 5b,
  task 7 and task 9 rehearsals of phase 6 acceptance criterion 5 found.

## Context

- **A web session lives in one tab.** Decision 0036 issues one-use codes. The
  page exchanges a code for a session token kept in `sessionStorage`. Only the
  inbox (`agatha inbox`), Settings (`agatha settings`) and the drafts' sign
  links printed a code. So `/board` in a new tab said "open the link", and no
  command printed a link to the Board, a task or a decision.
- **No way to draft `trace_level.changed`.** Decision 0127 makes sessions
  honor the level in force, but there was no command to set it.
- **`--implements` swallowed the task.** `agatha task update` declared
  `--implements` with `nargs="+"`. So `agatha task update --implements D TASK`
  read TASK as a second decision and failed with "the following arguments are
  required: task".

## Decision

- **`agatha open [PAGE] [--team] [--port] [--open]`.**
  - It prints a one-use URL, made like the inbox's (`open_page`), and opens it
    when run in a terminal.
  - PAGE is `inbox` (the default), `board`, `history`, `sign` or `settings`,
    or the id or prefix of a task, decision or initiative of the team's log.
  - For an entity, the URL is that entity's page: `/t/<team>/tasks/<id>`,
    `/decisions/<id>` or `/initiatives/<id>`, with the parts URL-encoded as
    `web/src/routes.ts` makes them.
  - An unknown name fails with the list of pages.
  - The session model of decision 0036 is unchanged: still one code per tab,
    exchanged once, with the token in `sessionStorage`. The web's "no session"
    message now names `agatha open board`.
- **`agatha trace set --level 1|2|3 [--scope team|INITIATIVE]`.**
  - It drafts `trace_level.changed {scope, level}` for the passkey, like
    `rule define`.
  - It refuses, before drafting, a person who holds neither admin nor decider
    in the team or in that initiative. Those are the catalog's roles, read
    with core's `holders`.
  - The Sign page shows it as "Set trace level", with a "Trace level" field,
    in `en`, `es` and `pt-BR`.
- **`--implements` takes one value per option** (`action="extend"`,
  `type=comma_list`). It can be repeated (`--implements A --implements B`) or
  given a comma-separated list (`--implements A,B`), before or after the task.
  `task create` shares the option.

## Alternatives considered

- **`agatha board --open` only.** It covers the Board, but tasks and decisions
  would each need a command of their own; `open` covers every page.
- **Keep the web session in `localStorage`, so every tab shares it.** That
  widens decision 0036's session, which a person must decide. It is not done
  here.
- **Keep `nargs="+"` and document that the task comes first.** The rehearsal
  hit it, and argparse's error does not say why.
- **`agatha trace show`.** `agatha state` already prints `trace_levels`.

## Consequences

- Any web page is one command away from the terminal, and each tab still needs
  its own code.
- Setting a trace level no longer needs hand-written events.
- `--implements` with `nargs="+"` used to read several values after one flag.
  That form now fails: `--implements A B` reads B as the task. Repeating the
  flag or separating with commas replaces it. No script in the repository
  used the old form.
