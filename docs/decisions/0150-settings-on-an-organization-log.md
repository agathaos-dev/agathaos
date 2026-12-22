# 0150. Settings on an organization log

- Status: Accepted
- Date: 2026-10-29
- Source: Agatha task "Settings works on a node that holds an organization log"
  (`sha256:df175dc0…`), session `sha256:cf2abe2f…`.

## Context

The maintainer's node holds `org_example` (an organization log) next to `tm_example`.
The Settings page failed: `GET /api/t/org_example/members` and `/gates`
answered 500 (they read `doc["team"]`, which an organization's state does not
have), and the page loaded every log with `Promise.all`, so one failing log hid
the others. Adding `p_agatha_server` needed a draft made from the browser,
since the CLI had no command for `person.added`.

## Decision

- **The members view serves an organization log.** Spec 08 ("Events") keeps
  `person.added`, `key.*` and `role.*` in the organization log "as today", at
  scope `organization`, and core already reads that scope
  (`agatha_core.members.log_scope`). The view adds `kind` (`team` or
  `organization`), reads the log's id and name from either, and puts the log
  scope first; the gates view reads the log id the same way. The web shows an
  organization's heading as "Organization …" and its scope as "whole
  organization".
- **One log fails alone.** The page reads each log with `Promise.allSettled`;
  a log whose members call fails shows its error in its own section.
- **`agatha person add --person --name [--project]`** drafts `person.added`
  for the log `--project` names, refused by the same checks as the Settings
  page (`members.check_action`: an admin with a passkey, a `p_<name>` id, not
  a member already). No MCP tool gains it (invariant 5). `role grant` defaults
  to the log's own scope, so it grants at `organization` there.

## Alternatives considered

- **Leave organization logs out of Settings**, showing them on the
  organization pages of phase 10 only. Rejected: specs 08 and 09 give the
  organization pages no members section, and the organization admin would
  have no page to add a person or revoke a key.

## Consequences

- An organization admin manages the organization's people, keys and roles from
  the same Settings page as a project's; `MembersView.kind` tells them apart.
- `role grant` without `--scope` grants at the whole log's scope: `team`, or
  `organization` in an organization log.
- Other node reads of `doc["team"]` (the change report, `repos`) still assume a
  project log; they are not on the Settings path.
