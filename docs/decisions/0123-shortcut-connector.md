# 0123. The Shortcut connector: stories as system proposals, state as a label

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha session `sha256:de2df681…` on task "Shortcut connector"
  (`sha256:764a9d33…`), phase 6 acceptance criterion 2. The maintainer's phase 6 plan
  decided the mapping: a story enters as a system `task.proposed` with its
  description as the brief, a person accepts it, a changed story gives a system
  `task.updated`, epics map to initiatives in the node's configuration, and
  Agatha writes only a label. Readings: spec question 0036, answered with Agatha
  decision `sha256:294fefd8…`, alternative 0. No change to the event format.

## Context

Teams that plan in Shortcut need their stories in Agatha with the story's
description as the brief, and Agatha's computed state back in Shortcut. The
event format already allows it (decision 0107): a `system` actor may propose a
task with a `tracker` anchor, and update the task it proposed.

## Decision

- **Two packages.** `integrations/shortcut` (`agathaos-shortcut`, MIT) holds the
  REST client and the label rules: no Agatha code, so other tools can reuse it.
  `agatha_node.shortcut` (AGPL) does the rest, because it reads core's projection,
  seals briefs and signs with the node key. The node depends on the client
  package; nothing in it computes state (docs/ARCHITECTURE.md, invariant 1).
- **Configuration.** A person maps an epic to an initiative with
  `agatha shortcut map --epic E --initiative I`, kept in the node's
  `config.toml` (`teams.<team>.shortcut_epics`), which never syncs.
  `agatha shortcut token` stores the API token in
  `secrets/shortcut-<team>.token`, mode 0600, outside the config, the log and the
  repository. The token is also in the redaction list for imported descriptions.
- **Import.** `POST /api/v3/stories/search` per mapped epic, with
  `includes_description: true` (without it the documented answer has no
  description) and `updated_at_start` set to the latest `updated_at` seen for that
  epic. A story that no proposal in the log names, and not archived, becomes a
  `task.proposed` by the node's system actor (source `shortcut`):
  - title: the story's name, in NFC;
  - anchor: `{kind: tracker, system: shortcut, type: story, id, url}`, `url`
    being the story's `app_url` (anchors may carry other fields, SPEC section 7);
  - brief: the description, redacted, in NFC, cut with a note when it would not
    fit a plaintext (32 KiB); none when the description is empty.

  Whether a story was proposed is read from the log, never from local files: a
  story is proposed once, dismissed proposals included.
- **Updates.** For a task that accepted a connector's proposal, a story whose
  name or description differs from what a connector last imported into that task
  gives a system `task.updated`: the new title in `changes`, the new description
  as its brief (`changes: {}` with a brief alone). The comparison is with the
  connector's own last import, not the task's current brief, so a brief a person
  wrote is replaced only when the story itself changes. A story whose proposal
  was accepted since the last poll is read again with `GET`, so that an edit made
  while the proposal waited gives its update once accepted (spec 06).
- **Labels.** Each story the connector proposed carries `agatha:proposed`,
  `agatha:dismissed` or `agatha:<task state>` from core's projection. A label is
  written only when it differs from the last one this node wrote there: `GET` the
  story, send its labels without any `agatha:` one plus the new one, and check the
  story the `PUT` answers with. The documentation does not say whether `labels`
  replaces or adds; if the answer keeps or drops a label, the connector reports
  it and does not write that label again until the state changes.
- **Rate limit and paging.** The documented search takes no page parameters and
  answers with the whole array; the cursor keeps each poll to what changed. A
  client makes at most 100 requests (the API allows 200 per minute) and a poll
  runs every five minutes with ingestion in `agatha serve`; a label write starts
  only when its two requests fit. A 429 or a spent budget ends the poll; an
  epic's cursor moves only when all its stories were handled, so the next poll
  goes on from there.
- **Bookkeeping** in `teams/<team>/shortcut.json`: epic cursors, the labels
  written, the labels refused, the stories read after acceptance. Losing it costs
  requests, never a duplicate proposal.

## Alternatives considered

- **Everything in the node**, like GitHub ingestion. The brief and spec 06 place
  the connector in `integrations/shortcut`, and the client has no reason to be
  AGPL.
- **The connector in `integrations` calling the `agatha` CLI**, like the
  GitHub Action. It would need new CLI commands that emit system events with
  briefs, and polling runs inside `serve` anyway.
- **`GET /api/v3/search/stories`**, which pages with `next` (first 1000
  matches). It relies on the search operator language and a search index; the
  brief chose `POST /stories/search`, which filters by epic and update time
  directly.
- **Comparing with the task's current brief** for updates: a person's brief
  would be overwritten at the next poll after any story edit, including the
  connector's own label write.
- **Writing the link to the task view** (`external_links`): the maintainer's plan says
  Agatha writes only a label, and the task view is a loopback URL of each
  person's node. Proposed as Agatha decision `sha256:276437cf…`; only the label is
  written until it is signed.
- **Sleeping on 429** with `Retry-After`: the documentation names no header, and
  sleeping would hold the sync loop.

## Consequences

- The fixtures are synthetic, shaped from the documentation
  (`integrations/shortcut/tests/fixtures/README.md`), because no Shortcut test
  workspace exists yet (the maintainer, 2026-10-27). `agatha shortcut record` writes a real
  recording in the same format, with the token refused in it, and
  `--probe-labels` settles the `labels` semantics; an Agatha signal tracks it.
- Every node of a team whose person maps epics and stores a token polls them.
  Two nodes polling the same epic do not propose twice once their logs have
  synced, but between syncs they can (spec question 0036, item 3, accepted as is).
