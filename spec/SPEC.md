# Agatha event format — agatha/v0

Status: draft. This document is normative. The machine-readable catalog is
`schemas/catalog.json`; the reference implementation is
`reference/agatha_ref.py`; conformance is defined by `vectors/`.

"MUST", "SHOULD" and "MAY" are used as in RFC 2119.

## 1. Scope

This specification defines the event envelope, canonical serialization,
identifiers, signatures, actor identity, roles, event types, anchors,
validity rules, authority, ordering and storage of an Agatha log: a team log,
which holds one project, or an organization log, which holds the people and the
project registry of an organization (section 6, "Organizations and projects").
It does not define the state projection or any user interface; appendix A records the
conventions the projection vectors assume.

An implementation conforms if it reproduces every result in `vectors/`.

## 2. Envelope

Every event is a JSON object with these top-level fields:

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| format | string | yes | Always `agatha/v0` |
| id | string | yes | `sha256:` + lowercase hex digest (section 3) |
| team | string | yes | Team (project) that owns the log; in an organization log, the organization id |
| type | string | yes | Event type (section 6) |
| actor | object | yes | Who emits it (section 4) |
| clock | object | yes | Hybrid logical clock: `ms`, `c`, `node` |
| parents | array of id | yes | Latest events known to the emitting node, sorted; empty only for the first event of a log |
| data | object | yes | Type-specific content |
| content | object | no | Separable, suppressible free text: `hash`, `cipher`, `key_scope` |
| signature | object | yes | Section 3 |

Entities (initiative, task, decision, session, ...) are identified by the id
of the event that created them.

## 3. Canonical form, id and signature

**Canonical body.** Remove `id` and `signature`, then serialize with JSON
Canonicalization Scheme (RFC 8785) in UTF-8. The result is the byte string B.

Additional restrictions, so that every language produces the same bytes:

- Numbers MUST be integers within ±(2^53 − 1). Non-integer numbers are not allowed.
- All strings and object keys MUST be in Unicode NFC, without lone surrogates.
- Object keys MUST be unique.
- Absent optional fields are omitted. `null` is not allowed.

**Id.** `id = "sha256:" + hex(SHA-256(B))`.

**Signed message.** `M = "agatha/v0:" + id`, UTF-8 encoded.

**Schemes.**

| Scheme | Used by | Signed data | `signature` fields |
| --- | --- | --- | --- |
| ed25519 | nodes, agents, system | M | `scheme`, `key`, `value` (base64url, no padding) |
| webauthn-es256 | persons (passkey or security key) | challenge = SHA-256(M) | `scheme`, `key`, `value`, `authenticator`, `client` |
| webauthn-es256-batch | persons, several events at once ("Batch signatures" below) | challenge = SHA-256(M_B) | `scheme`, `key`, `batch`, `value`, `authenticator`, `client` |

Byte strings are encoded as base64url without padding. For webauthn-es256
and webauthn-es256-batch, `value` is the DER-encoded ECDSA signature,
`authenticator` the authenticatorData and `client` the clientDataJSON, each as
returned by the authenticator. In `key.registered` and
`team.created.initial_key`, `public_key` is the raw ed25519 key (32 bytes) for
`node` keys, the raw X25519 key (32 bytes) for `encryption` keys and the
uncompressed P-256 point (65 bytes) for `presence` keys. `initial_key` (of
`team.created` and of `organization.created`) is
`{"key": <key id>, "public_key": <bytes>}`, a presence key of the actor.

For webauthn-es256: the challenge in `client` MUST equal base64url(SHA-256(M));
the type MUST be `webauthn.get`; the origin MUST be in the team's
`webauthn_origins` (those of `team.created` and of the `team.origin_added`
events in the event's causal history, section 8); the UP and UV flags MUST be
set, and BS MUST NOT be set without BE. `rpIdHash` MUST equal the SHA-256 of
the host of the origin in `client` (never a registrable suffix of it), or of
one of the team's RP IDs (those of the `team.rp_id_added` events in the
event's causal history, section 6, "Team RP IDs"). A passkey therefore signs
at origins with the host it was created for and, when it was created for a
team RP ID, at every origin of the team. Assertions with `crossOrigin` true or
a `topOrigin` are invalid. The signature counter is not checked.

**One RP ID.** A team reached at several origins SHOULD add one RP ID, so each
person needs one passkey for all of them. Browsers let an origin use an RP ID
of another host through Related Origin Requests (W3C Web Authentication Level
3, section 5.11): the RP ID's host serves `/.well-known/webauthn`, JSON with an
`origins` array listing the calling origin. In the assertion, `client` names
the calling origin and `rpIdHash` the RP ID. The well-known file is the
browser's check and is not part of the event: a verifier reads only the
team's origins and RP IDs from the log. Browsers skip a listed origin that has
no registrable domain (such as `http://localhost`): such an origin keeps
signing with passkeys of its own host. Presence keys created for any host of
the team's origins keep verifying the events they signed and keep signing
where they did: adding an RP ID rewrites nothing.

**Batch signatures.** A person MAY sign several events with one assertion,
scheme webauthn-es256-batch. `batch` lists the ids of the events signed:
sorted, without repeats, 2 to 32 of them, the event's own `id` among them. The
signed message is `M_B = "agatha/v0:batch:" + ids`, where `ids` are the ids of
`batch` joined by `,`, UTF-8 encoded; the challenge is SHA-256(M_B). Every
event of the batch carries the same `key`, `batch`, `value`, `authenticator`
and `client`. Every rule of webauthn-es256 applies, except that the challenge
in `client` MUST equal base64url(SHA-256(M_B)). Each event is verified alone:
with its key and the team's origins (section 8), never with the other events
of its batch. The prefix keeps M_B apart from the message of a single signature
(`agatha/v0:sha256:…`) and from that of a wrap record (`agatha/v0:wrap:…`).

- *Not atomic.* A batch approves each of its events, not their whole. An event
  published without the rest of its batch is valid, and so is each event of the
  batch published later. An invitation batch (below) is the exception.
- *Excluded types.* A type's catalog `batch` says whether a batch may sign it:
  absent, it may; `false`, never (`team.created`, `organization.created`,
  `team.origin_added`, `team.rp_id_added`, `team.organization_set`); `"replicas"`, only an event
  that carries `replicates` (section 6: `key.*`, `role.revoked`); `"invitation"`,
  an event that carries `replicates` or one of an invitation batch
  (`person.added`, `role.granted`).
  Any other event of these types signed with webauthn-es256-batch is invalid
  (section 8, step 4). Access control stays one gesture per event in the log
  where it is decided, but for an invitation batch; its copies in the projects of an organization may be
  approved together. Who may sign a replica is unchanged (section 9): a node
  or encryption key replica is registered by its own person, so an admin's
  batch replicates people, presence keys and roles, and each person approves
  the replicas of their own node and encryption keys in a batch of their own.
- *Invitation batch.* An admin MAY add a person and grant them roles with one
  assertion: a batch of exactly one `person.added` and `role.granted` events of
  that same person, all of one log, none carrying `replicates`. Each
  `role.granted` reaches the `person.added` through parents that are events of
  the batch (a chain such as `person.added` <- `role.granted` <- `role.granted`),
  and the `person.added` has no event of its batch in its causal history. The
  structural check (section 8, step 4) checks an event against the events of its
  batch it reaches that way: they carry the same `signature` and are an
  invitation batch together; otherwise the event is invalid (`batch_shape`). A
  `person.added` reaches none, so the projection checks the whole batch: an
  invitation batch counts whole, each of its events only once every event of
  its batch is in the log (section 9, "Invitation batches"). A batch that holds
  two `person.added`, a `role.granted` of another person or any other event
  never adds anyone.
- *Across logs.* The ids of a batch MAY name events of several logs of one
  organization (its organization log and project logs, or project logs only),
  so one assertion replicates a person into every project. Each event is still
  verified alone in its own log, with that log's keys and origins.
- *Adoption.* An implementation that does not know this scheme finds such an
  event invalid, and invalid events are never rewritten (section 8). A team
  signs its first batch only once every node that reads its log verifies them.
  The same holds for lists of proposals (section 6, "Lists of proposals"): an
  implementation that does not know `proposals` finds such an event invalid (it
  lacks `proposal`), so a team signs its first list only once every node that
  reads its log knows them.

**Separable content.** Suppressible free text is encrypted with the key of its
scope and stored outside the event log, addressed by its hash. The event
carries only `content.hash` (SHA-256 of the ciphertext), `content.cipher` and
`content.key_scope`. Suppression destroys the scope key and deletes the
ciphertext; event and id are unchanged.

- *Scope key.* 32 random bytes, identified by `key_scope` = `ks_` followed by 32
  lowercase hex digits (128 random bits). Its scope is `team` or an initiative id.
  A scope MAY have several scope keys; each `content` names the one it used.
  Scope keys are never written to the event log.
- *Readers.* The persons who hold `admin`, `decider`, `dev` or `observer` in
  the team scope or in the content's scope (`client` does not read). A scope key
  is wrapped for every registered, unrevoked `encryption` key of a reader.
- *Plaintext.* A canonical JSON object (this section) with a `kind`; at most
  32 KiB. The known kinds and their fields:
  - `session.summary`: `text`, the summary of a session.
  - `analysis.sarif`: the log of an analysis evidence (section 6): `media_type`
    `application/sarif+json`, `encoding` `gzip+base64url` and `data`, a SARIF
    2.1.0 log gzipped and encoded as base64url.
  - `task.brief`: `text` (Markdown), a task's scope and acceptance criteria,
    carried by `task.proposed`, `task.created` and `task.updated`.
  - `initiative.brief`: `text` (Markdown), carried by `initiative.updated`
    (with `changes` `{}` when only the brief changes). `initiative.created`
    carries none: its key scope would be its own id.
  - `decision.rationale`: `text` (Markdown), the reasons behind a decision,
    carried by `decision.proposed`.

  The projection never decrypts, so it cannot check a kind: a reader ignores
  content whose kind is not the one its event's type carries.
- *Blob.* `content.cipher` = `aes-256-gcm`: a random 96-bit nonce,
  `blob = nonce || ciphertext || tag`, with additional authenticated data
  `"agatha/v0:content:" + team + ":" + key_scope` (UTF-8).
  `content.hash` = `"sha256:"` + lowercase hex of SHA-256(blob).
- *Wrapping.* A scope key is given to a node by wrapping it for that node's
  `encryption` key (section 4) with HPKE (RFC 9180), base mode, single-shot,
  suite DHKEM(X25519, HKDF-SHA256), HKDF-SHA256, AES-256-GCM, empty AAD and
  `info = "agatha/v0:scope-key:" + team + ":" + scope + ":" + key_scope + ":" + recipient`
  (UTF-8), where `recipient` is the recipient's key id. The wrapped value is
  `enc || ciphertext`.
- *Wrap record.* A JSON object with `format` (`agatha/v0`), `team`,
  `key_scope`, `scope`, `recipient`, `wrapped` (base64url of the wrapped value)
  and `signature` (`scheme` `ed25519`, `key`, `value`). The signature is made
  with the wrapping node's `node` key over
  `"agatha/v0:wrap:sha256:" + hex(SHA-256(B))`, where B is the canonical form of
  the record without `signature`. A reader MUST ignore a record whose signature
  does not verify with a registered, unrevoked `node` key of a person who may
  read the scope, or whose recipient is not a registered, unrevoked
  `encryption` key of such a person.
- *Suppression.* `content.suppressed` names a `key_scope`. From then on every
  node MUST refuse to decrypt content of that key scope and MUST delete the
  wrap records and blobs it holds for it (section 10). Content written later in
  the same scope uses a new scope key.

## 4. Identity

| actor.kind | Fields | Identity | Accepted signature |
| --- | --- | --- | --- |
| person | kind, person | the person | webauthn-es256 or webauthn-es256-batch with a `presence` key of that person |
| agent | kind, person, tool, role? | person + tool | ed25519 with a `node` key of that person |
| system | kind, node, source | the node | ed25519 with that node's key |

`tool` is one of the values in the catalog or `other:<name>`. Two instances
of the same tool for the same person are the same agent; sessions tell them
apart. `role` is informative.

A `node` key MUST NOT sign person events. A key on disk is reachable by any
agent on the same machine; only `presence` keys (user presence and
verification on every signature) can carry human authority.

An `encryption` key is the X25519 public key (32 raw bytes) of one node, with
`data.node` naming the node. It is registered, like a node key, by an event
signed with its person's presence key. It never signs: its class matches no
actor kind. It receives wrapped scope keys (section 3).

Keys are registered with `key.registered`. The first presence key is
registered by the first event of the log, `team.created` or
`organization.created`. A node key is registered by an event signed
with its person's presence key. Revocation does not invalidate earlier events.

System events that describe verifiable facts (commits, merges, CI runs,
deployments) MUST anchor them with references checkable at the source.

## 5. Roles

Roles are granted to persons only, with a scope (team or initiative in a team
log; `organization` in an organization log): `admin`, `decider`, `dev`,
`observer`, `client`. A role in an organization log gives no role in its
projects; a project's roles are granted, or replicated (section 6), in its log. The catalog also uses two
relational roles: `owner` (owner of the key) and `queue_owner` (the person
whose queue it is).

A decision MAY be superseded by any person holding `decider` in its scope,
with `decision.superseded` referencing the original and, in `by`, the new
decision that takes its place. The original remains in the log; it stops being
in force when the new decision is signed.

An event carrying authority is valid if its signer held the required role in
the event's causal history (events reachable through `parents`). Section 9
defines how roles are held and the other authority rules.

## 6. Event types

See `schemas/catalog.json` for allowed actor kinds, required roles and
required `data` fields of every type, and, in a type's `one_of`, the groups of
`data` fields of which an event carries exactly one. Groups:

- Team and access: `team.created`, `team.origin_added`, `team.rp_id_added`, `team.organization_set`, `repo.linked`, `repo.unlinked`, `person.added`, `key.registered`, `key.revoked`, `role.granted`, `role.revoked`.
- Organizations: `organization.created`, `project.created`, `project.repo_added`, `project.repo_removed`, `project.archived`.
- Work: `initiative.*`, `task.*`, `dependency.*`, `queue.proposed`, `queue.confirmed`, `proposal.dismissed`. Only persons create tasks; agents, and connectors (`system`), propose them with `task.proposed`.
- Execution: `session.started`, `session.ended`, `attempt.recorded`, `step.recorded`, `delivery.observed`, `evidence.recorded`.
- Decisions: `decision.proposed`, `decision.signed`, `decision.rejected`, `decision.superseded`.
- Governance: `rule.defined`, `rule.retired`, `gate.configured`, `gate.evaluated`, `trace_level.changed`, `content.suppressed`.
- Signals: `signal.raised`, `signal.handled`. A signal bypasses queues and goes straight to the deciders of its scope.

Conflicts are not events; the projection derives them.

**Organizations and projects.** An organization groups isolated projects and
the people they share. Each project has its own log, a team log: the `team` of
its events is the project id, and its state is computed from its log alone. An
organization has an organization log, whose first event is
`organization.created` and whose `team` is the organization id: `org_` followed
by lowercase letters, digits, `_` or `-` (catalog `organization_pattern`), 1
to 63 of them. Every other field this section calls `organization` has that
form. The catalog's `logs` of a type names the logs it belongs to (`team` when
absent); section 9 ("Logs") rejects the others. Its `batch` says whether a
batch signature may sign it (section 3).

- `organization.created` has the data of `team.created`; its creator holds
  `admin` at scope `organization`.
- `project.created` registers a project: `project`, its id (the `team` of its
  log), `name`, `repos`, a non-empty list of repos of the form of section 7,
  sorted, without repeats, and `log`, a label of its log (a remote is node
  configuration, not log state). `project.repo_added` and
  `project.repo_removed` name a `project` and one `repo`. `project.archived`
  names a `project`: it changes no more, and its log stays.
- In a team log, `team.created` MAY carry `organization` and `project_event`,
  the id of the `project.created` that registered the project in the
  organization log. `team.organization_set` links an existing team log to an
  organization with the same two fields. `repo.linked` and `repo.unlinked`
  name a `repo` of the project.
- *Replicas.* An organization's people, keys and roles reach a project by
  copies in its log: `person.added`, `key.registered`, `key.revoked`,
  `role.granted` and `role.revoked` MAY carry `replicates`, an object with
  exactly `organization` and `event`, the id of the organization-log event the
  copy is made from. A replica is an ordinary event of the project log, valid
  on its own signature and roles there; `replicates` is not checked against the
  organization log by the projection, which sees one log. A node that holds
  both logs warns when the original is missing or differs. A role at scope
  `organization` is replicated at scope `team`.

**Tasks.** `task.proposed` and `task.created` MAY carry `implements`, the
decisions the task applies: a list of event ids, sorted, without repeats.
`task.proposed` MAY carry `anchors`; a connector's proposal names its tracker
item with a `tracker` anchor (section 9). `task.updated` changes a task:
`task` names it and `changes` is an object with only the optional fields
`title`, a non-empty string, and `implements`, of the form above, which
replaces the whole list (an empty list clears it). `changes` is `{}` when only
the brief changes. `task.updated` MAY carry `anchors`. Any other field in
`changes`, or a field of another type, makes the event invalid (section 8,
step 3). A task's brief is its separable content (section 3, `task.brief`).

**Team origins.** `team.origin_added` adds one WebAuthn origin to the team's
`webauthn_origins`: `origin`, as a WebAuthn client writes it in
clientDataJSON, `http://` or `https://`, then a host in lower case (letters,
digits, `.` and `-`, starting and ending with a letter or digit) and an
optional `:` port from 0 to 65535, with no path, query, fragment or
credentials. Any other form makes the event invalid (section 8, step 3). An
origin counts for the events that have its addition in their causal history
(section 8); origins are never removed. Passkeys created at another host keep
signing at the origins of their host; a person signs at a new host with a
presence key created there, registered by `key.registered` (section 4), or
with a passkey of a team RP ID.

**Team RP IDs.** `team.rp_id_added` adds one WebAuthn relying party ID to the
team: `rp_id`, a domain name in lower case of two labels or more (each label
letters, digits and `-`, starting and ending with a letter or digit; at most
253 characters), with no scheme, port or path. Any other form makes the event
invalid (section 8, step 3). An RP ID counts for the events that have its
addition in their causal history (section 8), like an origin, and is never
removed. Its host is expected to serve `/.well-known/webauthn` listing the
team's other origins (section 3, "One RP ID"); nothing checks that from the
log. An organization log adds RP IDs the same way.

**Queues.** A `queue.proposed`, emitted by a node (`system`), proposes the
order of one person's work: `person`; `tasks`, task ids in the proposed order,
without repeats (an empty list proposes no work); and `basis`, what the order was
computed from, so that anyone can compute it again (appendix A, "Queues"): an
object with `algorithm`, a non-empty string naming the algorithm, and `events`,
a non-empty list of event ids, sorted, without repeats, the log as the node saw
it (its heads). `basis` MAY carry other fields. A `queue.confirmed` names its
`proposal` and lists in `tasks`, without repeats, the order the person confirms:
the proposal's tasks, reordered (section 9).

**Dismissals.** `proposal.dismissed` takes an open proposal out of the inbox:
`proposal` names a `task.proposed`, a `dependency.proposed` or a
`queue.proposed`, or `proposals` lists several (below). A dismissal is not
final: a later `task.created`, `dependency.confirmed` or `queue.confirmed`
acting on the proposal still holds (section 9).

**Lists of proposals.** `dependency.confirmed` and `proposal.dismissed` name
what they act on with exactly one of two fields (catalog `one_of`): `proposal`,
one event id, or `proposals`, a list of event ids, sorted, without repeats,
from 2 to 256 of them. A list acts on each of its proposals as an event naming
it in `proposal` would, and on all of them or on none (section 9). An event
with both fields or neither, or with `proposals` of another form, is invalid
(section 8, step 3). One assertion signs several such events (section 3,
"Batch signatures"), so a person confirms or dismisses thousands of
dependencies with one gesture, each of them named in the log.

**CI evidence.** An `evidence.recorded` of `kind` `ci` from a CI run carries
`workflow`, the name of the workflow that ran, a non-empty string. The field is
optional, and typed on any evidence that has it.

**Analysis evidence.** An `evidence.recorded` of `kind` `analysis` that
summarizes the results of an analyzer (for example a SARIF 2.1.0 file) carries
`source`, the analyzer (for example `semgrep`); `counts`, the number of results
by SARIF level, an object with exactly the levels of the catalog enum
`analysis.level` as fields, each an integer ≥ 0; `new`, the number of results
that are new relative to a baseline, an integer ≥ 0; and `new_counts`, the new
results by SARIF level, an object of the form of `counts`. The baseline is the
analyzer's own (the results' `baselineState`), or a log of the same analyzer on
the baseline commit. The four fields are optional, and typed on any evidence
that has them.

**Review evidence.** An `evidence.recorded` of `kind` `review` from a review
submitted on a forge carries `reviewer`, the forge account that submitted it, a
non-empty string. Its `result` is the review's state as the forge reports it,
in lower case (on GitHub: `approved`, `changes_requested`, `commented` or
`dismissed`), and its `refs` hold the `pr` anchor of the PR and, when the forge
names one, a `commit` anchor of the commit reviewed. The field is optional, and
typed on any evidence that has it.

**Merge time.** A `delivery.observed` of `kind` `pr_merged` MAY carry
`merged_at`, when the forge merged the PR, as the forge records it: a UTC time
of the form `YYYY-MM-DDTHH:MM:SSZ` (RFC 3339 with whole seconds) naming a real
calendar date and a time from `00:00:00` to `23:59:59`. The event's `clock.ms`
is when a node observed the merge, which may be later. The field is typed on
any delivery that has it.

**Merge files.** A `pr_merged` MAY carry `changed_files`, the number of files
its merge commit changes against its first parent (every file of a root
commit), an integer ≥ 0, as read from a clone of the repository when a node
observed the merge. The merge's `file` anchors whose `commit` is the merge
commit then name those files, sorted by path, without repeats. They MAY be fewer
than `changed_files`: a node bounds the list, and a path that is not valid
text in canonical form cannot be named. Without `changed_files`, the merge's
files are not recorded. The field is typed on any delivery that has it.

**Returns.** A `decision.proposed` MAY carry `returns_to`, an event id: the
decision (its `decision.proposed`) the code returns to. A return undoes, with
revert commits merged like any other change, every merge after that decision's
point; history is not rewritten. Its `commit` anchors name the merge commits to
revert, and its `pr` anchors their PRs. The field is typed on any decision
that has it; section 9 checks what it names, and appendix A ("Decisions") says
which decisions a return reverted.

## 7. Anchors

| kind | Fields |
| --- | --- |
| repo | repo |
| commit | repo, sha |
| pr | repo, number |
| file | repo, path, commit |
| symbol | repo, symbol (SCIP symbol), commit |
| tracker | system, type, id |
| ci | provider, run |
| task | task |

`repo` is host plus path, lowercase, without scheme or `.git`. `file` and
`symbol` anchors MUST include the commit at which they were observed, and MAY
include `line`, the 1-based line observed, an integer ≥ 1 (catalog
`anchors_optional`). A `task` anchor names a task by the id of its
`task.created`. Anchors MAY carry other fields.

## 8. Validity and order

**Structural check (on receipt).** In this order:

1. Required fields present; `format` known.
2. `id` equals the hash of the canonical body.
3. Type known; `actor.kind` allowed for the type; required actor and `data`
   fields present, and exactly one field of each of the type's `one_of` groups
   (the first field of the group is missing when none is). Then: no top-level
   fields other than those of section 2,
   each of the type section 2 gives it, with `clock.ms` and `clock.c`
   non-negative integers; `parents` sorted and without repeats; `data` fields
   have the types and enum values of the catalog; anchors carry their catalog
   fields, and their optional fields the types of section 7; `repo` values
   have the form of section 7; `tool` is a catalog tool or `other:<name>`;
   `scope` is `team`, `organization` or an event id; the `team` of
   `organization.created`, `organization`, `project_event`, `repos` and
   `replicates` have the form of section 6 ("Organizations and projects"); `signature.batch` is present exactly
   when the scheme is webauthn-es256-batch, in the form of section 3 ("Batch
   signatures"); public keys have the length of their class (section 3); the
   fields that sections 6 and 8 type have those types; the rules an event
   carries have the fields of their kind (section 8, "Rules"); `implements`
   and the `changes` of `task.updated` have the form of section 6 ("Tasks");
   the `tasks` of queue events and the `basis` of `queue.proposed` have the
   form of section 6 ("Queues"); `proposals` has the form of section 6 ("Lists
   of proposals").
4. `signature.scheme` allowed for `actor.kind`, and webauthn-es256-batch only on an event a batch may sign (section 3, catalog `batch`); key registered; key class matches `actor.kind`; signature valid; an event of an invitation batch fits the events of its batch it reaches through parents (section 3, "Invitation batch"; `batch_shape`).
5. All `parents` known. Otherwise the event is pending, not rejected.
6. `clock.ms` is greater than or equal to every parent's `clock.ms`.

Keys, origins and RP IDs are those registered in the event's causal history
(and, for `team.created`, by the event itself); origins are those of
`team.created` and of `team.origin_added`, RP IDs those of
`team.rp_id_added`: a key registered by a concurrent event is unknown. An event whose parents are not all known is pending once steps 1 to 3
and the scheme check of step 4 pass; the rest of step 4 and step 6 are
evaluated when its parents are known. The verdict does not depend on the order
in which events arrive.

Invalid events are stored and listed, never deleted or rewritten.

**Authority check (in the projection).** Section 9.

**Order.** Topological order over `parents`. Among concurrent events, order
by `clock.ms`, then `clock.c`, then `id`. No validity rule may depend on the
validating node's local time.

**Clock.** On emission, `ms = max(local wall time, max parent ms)`. If `ms`
equals the maximum parent `ms`, `c` = (max `c` among parents with that `ms`) + 1;
otherwise `c` = 0.

**Conflicts.** Concurrent incompatible events produce a conflict and a pending
decision: two `queue.confirmed` for the same person; two of `decision.signed`,
`decision.rejected` or `decision.superseded` on the same decision;
`role.revoked` concurrent with an event using that role.

**Rules.** A rule is an object with a `kind`, a non-empty string. The catalog
lists the known kinds in `rules`, each with the fields it requires, and in
`rules_optional` the optional fields a kind may have; other fields are allowed.
In a rule of a known kind, `from`, `to`, `via`, `result`, `source` and
`workflow` are non-empty strings, `order` a non-empty list of non-empty
strings, `evidence_kind` a value of the catalog enum `evidence.kind`, `metric`
`new`, a value of `analysis.level`, or `new.` followed by a value of
`analysis.level`, `op` a value of `rule.op`, and `value` an integer. A rule of a
known kind without one of its fields, or with one of another type, makes the
event that carries it invalid (step 3). A rule of an unknown kind is valid, so
that a log written by a newer node stays valid; the gates that enforce it
report it as unknown (appendix A).

A rule is defined by `rule.defined` (`data.rule`) or carried by a decision. A
`decision.proposed` MAY carry `data.rule`, the rule whatever the choice, or
rules on its alternatives: each alternative given as an object MAY carry
`rule`. Not both: a `decision.proposed` with `data.rule` and an alternative
with `rule` is invalid (step 3). The rule of a decision signed with a choice is
`data.rule`, or the `rule` of the alternative the choice names (section 9,
"Decisions"); it has none when that alternative carries none.

The version of a rule is the id of the event that carries it: the
`rule.defined`, or the `decision.proposed`, whichever form it uses. A defined
rule is in force from its definition until a `rule.retired` names it: then it
is out of force for good, and the `rule.defined` stays in the log. A
decision's rule is in force while the decision is signed and in force
(appendix A, state `signed`): not before its signature, and no longer once a
new decision supersedes it (section 5); the new decision's rule, if it carries
one, is another version. It is also in force while the decision is conflicted
between signatures only, when the alternatives they choose carry the same
rule; a conflict with a rejection or a supersession enforces nothing.

**Gates.** `gate.configured` lists in `rules` the versions (event ids) of the
rules the gate enforces. For each version it lists, an evaluation enforces the
rule in force of that version; for a decision superseded by another
(appendix A, `superseded_by`, followed recursively), the rule in force of the
decision at the end of that chain, under that decision's version. A
replacement that carries no rule enforces nothing in that slot. The optional
`gate.configured.replaces` names a gate the new one replaces: from then on the
replaced gate counts at no point (merge, close or deploy), and its results and
disputes block nothing.

**Gate evaluations.** A `gate.evaluated` MUST include `commit`,
`scanner_version`, `index_hash`, `rule_versions`, `result` and `violations`.

- `commit` is the commit evaluated. A `merge` gate evaluates the head of the
  PR, and its optional `base` records the commit the head was compared with,
  the merge base: only the violations the PR introduces count. `close` and
  `deploy` gates are evaluated without a base, so every violation at the
  commit counts.
- `scanner_version` and `index_hash` name the scanner and the index it built
  (covering base and head); both are `none` when no structural rule is in
  force and no scanner ran.
- `rule_versions` is the sorted list, without repeats, of the versions (event
  ids) of the rules the evaluation enforced.
- `evidence` (optional) is the sorted list, without repeats, of the ids of the
  evidence its evidence rules read, each in its causal history (appendix A,
  "Rules"). A re-run of an evaluation reads the evidence it lists.
- Every entry of `violations` is an object that names in `rule` the version
  of the rule it breaks; appendix A gives its other fields.

An evaluation is reproducible: any node can re-run it and MUST get the same
result. Two evaluations of the same gate, target, `commit`, `base`,
`rule_versions` and `evidence`, whatever their `scanner_version` and
`index_hash`, agree when they have the same `result` and `violations`
(anchors included); otherwise they are disputed. An absent `base` or
`evidence` is a value of its own, equal only to another absent one.

On a gate with `evaluators`, only the evaluations signed by one of them set
the gate's results; any other evaluation valid by authority can only dispute
them. A dispute is resolved by the first `gate.evaluated` in canonical order of
the same gate and target, signed by one of the gate's `evaluators`, that has in
its causal history two evaluations of the dispute that do not agree, and with
which every evaluation of the dispute that is not in its causal history
agrees: the re-evaluation that finds a dispute does not resolve it, and only
an evaluation that disagrees with the one that resolved it reopens it. A node
that finds an open dispute that no signal names, on a gate not replaced, raises
a signal to the deciders: a `signal.raised` whose `evaluations` (optional, a
list of event ids) lists the disputed evaluations (appendix A, "Conflicts").
A gate with `strict` only accepts evaluations signed by its trusted evaluators
(section 9); the evaluators of any gate are the ones trusted to resolve its
disputes.

## 9. Authority

Authority is checked in the projection, for each valid event in canonical
order, against the event's causal history. An event that fails is listed as
invalid by authority, with the reason in parentheses below, and changes no
state. It stays in the log.

**Team.** The first event of a log is a `team.created` or an
`organization.created` with empty parents. Only one counts, once; a later one
of either type is invalid (`team_exists`). Every other event MUST have that
first event in its causal history (`no_team`) and carry its `team` value
(`wrong_team`). The creator is added as a person and holds `admin` for the
log (scope `team`, or `organization` in an organization log); every other
role is granted with `role.granted`.

**Logs.** An event whose type's catalog `logs` does not include its log's
kind (`team` for a log started by `team.created`, `organization` for one
started by `organization.created`), or that carries `replicates` in an
organization log, is invalid (`wrong_log`). The scope that covers a whole log
is `team` in a team log and `organization` in an organization log; the other
one names nothing there (`reference_unknown`, as for an initiative not in the
history). The roles this section requires "in the team" are required at that
scope.

**Organizations and projects.** All need `admin`: `project.*` at scope
`organization`, `team.organization_set`, `repo.linked` and `repo.unlinked` in
the team (`role_missing`). In canonical order:

- `project.created` needs a `project` not created before (`project_exists`)
  and repos that no active project holds (`repo_exists`).
- `project.repo_added`, `project.repo_removed` and `project.archived` name a
  project created in their causal history (`reference_unknown`) and not
  archived (`invalid_transition`). An added repo is held by no active project,
  this one included (`repo_exists`); a removed repo is the project's and not
  its last (`invalid_transition`). An archived project holds no repo.
- `team.organization_set` needs a team log not yet linked to an organization,
  by its `team.created` or an earlier `team.organization_set`
  (`organization_exists`).
- `repo.linked` needs a repo not linked (`repo_exists`); `repo.unlinked`, a
  linked one (`invalid_transition`).

That a project's people are people of its organization is checked by the
nodes that hold both logs, not here.

**Keys.** The signing key MUST be registered in the event's causal history
(`key_unregistered`) and not revoked there (`key_revoked`). Person and agent
events need a key whose `person` is the actor's person; system events need a
key registered with `data.node` equal to `actor.node` (`key_not_owned`).

**Origins.** `team.origin_added` needs `admin` in the team (`role_missing`),
and an origin not already among the team's origins in its causal history
(`origin_exists`). A person event's assertion was made at an origin (the
`origin` of `client`, section 3) that MUST be an origin of `team.created` or of
a `team.origin_added` valid by authority in the event's causal history
(`origin_unregistered`). `team.rp_id_added` needs `admin` in the log
(`role_missing`) and an RP ID not already added in its causal history
(`rp_id_exists`). A person event whose `rpIdHash` is not the SHA-256 of its
origin's host MUST name an RP ID of a `team.rp_id_added` valid by authority in
its causal history (`rp_id_unregistered`). The structural check counts every
structurally valid addition (section 8); these checks count only those valid by
authority.

**Invitation batches.** An event of an invitation batch (section 3) is invalid
until every id of its `batch` is an event of the log (`batch_incomplete`), and
invalid when those events do not all carry its `signature` or are not one
`person.added` and `role.granted` events of that same person, none a replica
(`batch_shape`). It is otherwise checked as if signed alone.

**Key registration.** A node key is registered only by its own person, never
by an admin (`role_missing`). A presence key is registered by its person or by
an admin (catalog roles `owner`, `admin`). A key id registered twice: the later
registration is invalid (`key_exists`), and an event signed with that key id
MUST verify with the key of the earlier one (`bad_signature`).

**Roles.** A role is held at an event if a grant of it is in the event's causal
history and every revocation of it in that history is also in the grant's
history: a grant after a revocation grants again, and a grant concurrent with a
revocation leaves the role revoked. Scope `team` (`organization` in an
organization log) covers everything; an
initiative scope covers that initiative, its tasks, its decisions and the roles
granted in it. `role.granted` and `role.revoked` need `admin` in a scope
covering `data.scope` (`role_missing`).

**References.** Referenced entities MUST be in the event's causal history and
of the right type (`reference_unknown`). This includes the optional `task`,
`session` and `sessions` of deliveries, the optional `task` and `session` of
evidence, every entry of `gate.configured.rules` (a rule version: a
`rule.defined`, or a `decision.proposed` that carries a rule, in `data.rule`
or on an alternative), the optional `gate.configured.replaces` (a
`gate.configured`), `rule.retired.rule` (a `rule.defined`: a decision's rule
is superseded, not retired), every entry of the optional `evidence` of
`gate.evaluated` (an `evidence.recorded`), every entry of the optional
`evaluations` of `signal.raised` (a `gate.evaluated` valid by authority),
`task.updated.task` (a `task.created`), every entry of `implements` (a
`decision.proposed`, whatever its scope) on `task.proposed`, `task.created`
and in the `changes` of `task.updated`, and the optional `returns_to` of
`decision.proposed` (a `decision.proposed` with a `decision.signed` of it in
the event's causal history: a return goes back to a decision taken).

**Tasks.** A person's `task.updated` needs `dev` or `decider` in a scope
covering the task's initiative (`role_missing`). A `system` actor proposes and
updates tasks for a tracker it connects (section 4):

- its `task.proposed` carries at least one `tracker` anchor (`not_tracked`);
- its `task.updated` carries a `tracker` anchor that names the same item
  (equal `system`, `type` and `id`) as a `tracker` anchor of the proposal the
  task's `task.created` accepted (`not_tracked`): a task created without a
  proposal, or from a proposal without one, is never updated by a system;
- its `task.updated` does not change `implements` (`role_missing`): only
  persons link a task to decisions.

Concurrent updates of a task are not a conflict: the latest in canonical order
holds (appendix A, "Tasks").

**Dependencies.** A `dependency.proposed` names two tasks in its causal
history (`reference_unknown`), not the same task (`invalid_dependency`).
`dependency.confirmed` and `dependency.withdrawn` need `decider` in a scope
covering the initiative of the dependency's `from` task (`role_missing`). In
canonical order, a confirmation needs a dependency neither confirmed nor
withdrawn, and a withdrawal a confirmed one (`invalid_transition`). A
confirmation with `proposals` (section 6, "Lists of proposals") needs each of
them to be a `dependency.proposed` in its causal history (`reference_unknown`)
and to meet every rule of this paragraph; the first of them that fails, in the
order listed, gives the reason, and the event then confirms none.

**Queues.** A `queue.proposed` names a person and tasks in its causal history,
and every entry of `basis.events` is an event of that history
(`reference_unknown`). A `queue.confirmed` needs `decider` in the team, or to
be the queue's person (`queue_owner`; `role_missing`), and its `tasks` are
exactly the tasks of its proposal, in any order (`invalid_queue`). Concurrent
confirmations of one person's queue are a conflict (section 8).

**Dismissals.** `proposal.dismissed` needs the role that acts on the proposal
(`role_missing`): for a task proposal, `dev` in a scope covering its
initiative; for a dependency, `decider` as for its confirmation; for a queue
proposal, `decider` in the team or to be the queue's person. In canonical
order, the proposal is still open (`invalid_transition`): a task proposal no
`task.created` accepted, a dependency neither confirmed nor withdrawn, a queue
proposal no `queue.confirmed` names, and none dismissed already. Acting on a
dismissed proposal is valid: acceptance and confirmation win over a dismissal.
A dismissal with `proposals` needs each of them to meet these rules, with the
role its own kind needs, whatever the kinds of the others; the first of them
that fails, in the order listed, gives the reason, and the event then dismisses
none.

**Rules.** `rule.retired` needs `admin` in a scope covering the scope of the
`rule.defined` it names (`role_missing`), and no other retirement of that rule
in its causal history (`already_retired`).

**Strict gates.** `gate.configured.data.evaluators` lists the key ids of the
gate's trusted evaluators. Every entry names a `node` key registered with a
`node` (section 4) in the event's causal history (`reference_unknown`). A
strict gate accepts only `gate.evaluated` events signed by one of them, and a
strict gate without the list accepts none (`untrusted_evaluator`). A gate with
`evaluators` and without `strict` accepts any evaluation, but counts only its
evaluators' in its results (section 8).

**Decisions.** `decision.signed` and `decision.rejected` need no signature,
rejection or supersession of the decision in their causal history
(`decision_closed`). `choice` is an index into `alternatives`, an alternative
given as a string, or an alternative's `id` (`invalid_choice`).

A supersession replaces a decision (`original`) with a new one: `by` names a
`decision.proposed`, whose signature takes over. In its causal history,
`decision.superseded` needs:

- a signature or a supersession of the original, and every rejection of it
  there concurrent with one of them (`decision_not_signed`): a supersession
  resolves a signature concurrent with a rejection, never rejections alone;
- the original not superseded already, that is, its latest transition there
  not a supersession whose `by` has a signature there (`decision_closed`): the
  decision that replaced it is superseded instead;
- `by` a decision (`reference_unknown`), not the original, with no rejection
  and no supersession of it (`invalid_by`).

The original stays in force until `by` is signed; from then on it is
superseded and `by` is in force. Concurrent transitions of one decision are a
conflict (section 8); the decision is conflicted until a supersession that has
them all in its causal history.

## 10. Storage

Each team log is a git repository. Each event is one file:

    events/<first two hex chars>/<full hex digest>.json

The file contains the full event (with `id` and `signature`) in canonical
form plus a trailing newline. Files under `events/` are never modified or
deleted, so merging two logs never conflicts. Ciphertext of separable
content is not stored under `events/`.

**Content branch.** Blobs and wrap records of separable content live on the
branch `content` of the same repository:

    scopes/<key_scope>/blobs/<hex of SHA-256(blob)>
    scopes/<key_scope>/wraps/<recipient key id>.json

A blob file holds the blob bytes; a wrap record file holds the record in
canonical form plus a trailing newline. The branch keeps no history: it is
always a single commit without parents, replaced on every change (pushed with
a lease on the commit it replaces). A node merges by taking the union of its
files and the branch's, then dropping every scope listed as suppressed, every
path outside this layout, every blob whose name is not the hash of its bytes
and every wrap record that is not in canonical form, not at the path of its
`key_scope` and `recipient`, of another team, or not signed by a registered
`node` key (section 3); of two wrap records left at one path it keeps the one
whose file has the smaller SHA-256. Deletions follow `content.suppressed` events, never the
absence of a file.

## 11. Conformance vectors

| File | Covers |
| --- | --- |
| canonicalization.json | key order by UTF-16 code units, escapes, non-BMP text, integer limits; rejection of floats, null, NFD, out-of-range integers |
| ed25519.json | canonical body, id, signed message and signature from a fixed seed |
| structural.json | valid, pending and invalid events (an `organization.created` whose `team` is not an organization id, a malformed `organization` or `project_event`, a project's repos not sorted or empty, `replicates` with another field or a malformed event id; a merge with a `merged_at` and with one of another form or an impossible date, a merge with `changed_files` and fewer file anchors, with a negative `changed_files` and with one that is not an integer, review evidence with a `reviewer` and with an empty one, person event with node key, tampered data, bad signature, clock before parent, actor kind not allowed, missing data field, parents not sorted, unknown key, key registered by a concurrent event or by a parent, pending before any key check, event signed with an encryption key, decisions carrying rules: well-formed, of an unknown kind, on alternatives, malformed, on an alternative and in `data.rule` at once; a return with `returns_to` and one whose `returns_to` is not an event id; a connector's task proposal with `implements` and a tracker anchor, `implements` not sorted; `task.updated` from a connector, with a brief only, with an unknown change, an empty title, `implements` not a list, from an agent; queue proposals with and without tasks, a repeated task, a basis without algorithm, without events or not sorted, a confirmation repeating a task, a dismissal by an agent; an added origin with a path or an upper-case host, an RP ID with a scheme, a port, an upper-case letter or one label; a confirmation and a dismissal of a list of proposals that pass step 3 and wait for their parents, and lists not sorted, repeating an id, of 1 and of 257 ids, holding a value that is not an id, with both `proposal` and `proposals`, and with neither) |
| webauthn.json | webauthn-es256 person events from a software authenticator: valid, backed up, missing UP or UV, challenge of another event, origin not in the team, create instead of get, RP ID a parent domain of the origin host, cross origin, BS without BE, a team origin signing with a team RP ID (a Related Origin Request), an RP ID that is not the team's |
| webauthn_batch.json | webauthn-es256-batch person events, each checked alone: the first and the last of a batch of three, one of a batch of 32; a `batch` that does not hold the event, is not sorted, repeats an id, holds 1 or 33 ids; `batch` with the single scheme, none with the batch scheme; an assertion of another list, a single assertion relabelled as a batch and the reverse; missing UV, a node key, an agent actor, each type a batch never signs (`organization.created` and `team.organization_set` included), access events without `replicates` other than an invitation batch; an invitation batch (a `person.added`, its `role.granted` checked with the `person.added` known, and with no parent of the batch: a `role.granted` of another person, beside two `person.added`, beside a decision, signed with another assertion, a `person.added` after a batch event, `role.revoked` and `key.registered` never joining one); replicas of a person, a presence key, a role and its revocation in a batch over two project logs, and the owner's node and encryption key replicas in one batch |
| ordering.json | the same DAG received in six orders yields one order |
| clock.json | clock rules |
| paths.json | storage paths |
| content.json | separable content: blob from a fixed key and nonce, invalid blobs, a scope key wrapped with HPKE from a fixed ephemeral key, a signed wrap record, a record moved to another recipient |
| projection/*.json | section 9 and appendix A: an organization log with two projects (repos added, removed and taken; a project created twice; an archived project; scope `team`, a work event and a replica there (`wrong_log`)), a person, passkey and organization observer replicated into two projects, a revocation replicated, a replica whose original is missing, `team.organization_set` on an existing team log and `repo.linked`, multi-repo task closure, superseded decision, supersession chain of three decisions, signature concurrent with a rejection resolved by a supersession, concurrent queues, concurrent role revocation, key revoked before use, suppression keeps state, team authority, team origins (an origin added by an admin and signed at with a passkey of its host, the first origin's passkey still signing, an addition by a dev and an event signed at it (`origin_unregistered`), an origin added twice (`origin_exists`)), team RP IDs (an RP ID added by an admin and signed under at another origin, the first origin's passkey still signing, an addition by a dev and an event relying on it (`rp_id_unregistered`), an RP ID added twice (`rp_id_exists`)), a Related Origin Request recorded from Chromium (`related_origin_recorded`), key ownership, node key registration, strict gate evaluators, PR closed without merge, squash commit of two tasks, CI evidence under PR tasks, session summary suppression, decision rule versions and supersession, rules of decisions conflicted between signatures or with a rejection, rules on alternatives, a retired rule, a gate listing rule versions, a gate following a supersession chain, a replaced gate, gate evaluators that are not node keys of a node, `requires_evidence` passing and failing, reading the merge commit and earlier commits of a PR and not reading `cancelled` evidence, `threshold` on analysis evidence passing and failing and re-run on the evidence an evaluation listed, a dispute resolved by a later trusted evaluation and reopened only by a disagreeing one, dispute inputs (another `index_hash` disputed, another `base` or `evidence` not), results set only by a gate's evaluators, a dispute signal anchored to a task, a chained batch signature giving the ids and state of single signatures, a batch published in part, an invitation batch counted whole (a person and two roles under one assertion, the batch published in part (`batch_incomplete`), two `person.added` concurrent in one batch and a `role.granted` of another person (`batch_shape`)), task -> decision links inherited from a proposal, replaced and cleared, naming no decision, with a decision's implementation going pending -> in_progress -> done, a connector's proposal and updates of the task that accepted it (`not_tracked`, `role_missing`), task and initiative briefs inherited, replaced and suppressed, the queue algorithm `queue/1` per person (in progress first, priorities with integers before labels, tasks unblocked, creation; no task of another's queue, of a cancelled initiative or blocked) and a proposal reproduced from its basis though a concurrent task precedes it, a proposal that ordered otherwise (`reproductions`), confirmations that are not a reorder of the proposal (`invalid_queue`) or by a dev who is not the queue's person, a basis naming an event outside the proposal's history, a later proposal replacing the earlier ones, dismissals of task, dependency and queue proposals (by role, not twice, acceptance and confirmation after a dismissal), returns to a decision (`returns_to` on a signed decision; to one outside the causal history, to one not signed there and to a task (`reference_unknown`); `reverted_by` set on the decisions whose merges a return names once its task is done, not before, and not on a decision whose merges it does not name), lists of proposals (confirmations and dismissals of several, all or nothing: a list naming a dependency where the signer is not a decider (`role_missing`), a confirmed dependency (`invalid_transition`) or a task (`reference_unknown`) changes none; task and dependency proposals dismissed in one list; a list confirmed after its dismissal; two lists under one assertion) |

A projection vector lists signed events, checkpoints and the expected state;
the expected state is partial, and its format is described in
`reference/gen_phase1_vectors.py`. A vector MAY also list `evaluations`: a
gate, a target, optionally the evidence a re-run reads, and the expected
evaluation of its evidence rules against the final state (appendix A,
"Rules"); and `reproductions`: a queue proposal, the order its basis gives
and whether that is its own (appendix A, "Queues").

## Appendix A. Projection conventions

This appendix is not part of the event format. It records the conventions the
projection vectors assume; a projection that conforms reproduces them.

**Deliveries.**

- A PR is identified by `(repo, ref)`; `pr_opened`, `pr_merged` and
  `pr_closed` carry the PR number as an integer `ref` (`invalid_ref`
  otherwise).
- A PR references a task through its `data.task`, its `data.session` (that
  session's task), or a `commit` anchor whose commit delivery carries `task`,
  `session` or `sessions`.
- A commit delivery MAY carry `sessions`, the sessions named by all its
  `Agatha-Session` trailers (several in a squash commit); each session's task is
  referenced. `session` is the first of them.
- `pr_merged` carries `data.merge_commit`, and `merged_at` when the forge
  gives it, and `changed_files` with `file` anchors at the merge commit when a
  node read them (section 6); the projection reads neither. A `deployment`
  lists the commits it deploys as `commit` anchors for its repo.
- A PR closed without merge (`pr_closed` and no `pr_merged`) does not count
  among its task's PRs. A merge is final: a `pr_merged` wins over a
  `pr_closed` of the same PR in any order.
- Evidence anchored to a commit (a `commit` anchor in `refs`) is listed under
  the tasks of the PRs containing that commit (their `commit` anchors and
  `merge_commit`), besides the task of its `task` or `session`.
- Evidence from ingestion carries `repo` and `ref`, so that `(type, kind,
  repo, ref)` identifies the fact, as for deliveries. For CI, `ref` is
  `<run id>/<attempt>` and `workflow` the run's workflow; for an analysis,
  `ref` is `<commit>/sha256:<hex>`, the analyzed commit and the SHA-256 of the
  analyzed log file as read; for a review, `ref` is `<PR number>/<review id>`.
- `prs.<key>` (keyed `pr:<repo>#<number>`) shows a PR's `repo`, `number`,
  `state` (`open`, `merged` or `closed`), `merge_commit`, `tasks`, `commits`
  (its `commit` anchors and merge commit, as `{repo, sha}`, sorted) and
  `evidence` (on those commits, in canonical order). `evidence.<id>` shows its
  `kind`, `result`, `anchors` (the anchors among its `refs`), `task`, and the
  `repo`, `workflow`, `source`, `counts`, `new` and `new_counts` it carries.

**Task state.** Precedence: `cancelled` > `deployed` > `done` > `in_review` >
`blocked` > `in_progress` > `open`.

- `open`: created, no session started. `in_progress`: a session started.
- `blocked`: an open or in-progress task with a confirmed dependency on a task
  that is neither done nor deployed. `dependency.proposed {from, to}` means
  `from` depends on `to`.
- `in_review`: at least one PR counts and the task is not done.
- `done`: at least one PR counts, all of them are merged, and the task's result
  for every `close` gate not replaced is `passed` (its latest evaluation that
  counts, "Conflicts" below).
- `deployed`: done, and the merge commit of every PR is in a deployment of its
  repo.

**Tasks.** "Latest" is the latest valid event in canonical order; concurrent
updates are not conflicts.

- `tasks.<id>.title`: the latest `title`, from its `task.created` or a
  `task.updated`.
- `tasks.<id>.implements`: from the latest `task.updated` whose `changes` set
  it, else its `task.created`'s, else the accepted proposal's, else `[]`.
- `tasks.<id>.brief`: `{event, hash, key_scope, suppressed}` of the latest event
  carrying content among the task's `task.updated`, its `task.created` and the
  proposal it accepted; absent when none does. Accepting a proposal needs no
  new content. `tasks.<id>.tracker`: the `tracker` anchors of the accepted
  proposal (`[]` without one).
- `task_proposals.<id>` shows `initiative`, `title`, `proposed_by` (`person`
  and `tool` of an agent, `node` and `source` of a system), `state`
  (`proposed`; `dismissed` once dismissed, with `dismissed_by`; `accepted` once
  a `task.created` names it, even after a dismissal), `task` once accepted,
  `implements` (`[]` when
  absent), `tracker` (its `tracker` anchors) and, when it carries one,
  `content` (`{hash, key_scope, suppressed}`).
- `initiatives.<id>.brief`: as a task's, from its latest `initiative.updated`
  carrying content.
- `decisions.<id>.implemented_by`: the tasks whose `implements` names the
  decision, in the order of their `task.created`, cancelled tasks included.
  `implementation`, over those tasks that are not cancelled: `done` when all
  are done or deployed, `pending` when none has started (no session and no PR
  that counts), `in_progress` otherwise; absent when there are none.

**Dependencies.** `dependencies.<id>` shows `from`, `to`, `origin` and
`state`: `proposed`, `confirmed` (`confirmed_by`), `withdrawn`
(`withdrawn_by`) or `dismissed` (`dismissed_by`), after its last transition in
canonical order. `blocked_by` (task state above) reads the confirmed ones. A
list of proposals (section 6) is the transition of each proposal it names:
`confirmed_by` or `dismissed_by` name the list's event, for dependencies as for
the task and queue proposals a dismissal lists.

**Queues.** `queues.<person>` is the last `queue.confirmed` of the person's
queue in canonical order: its `proposal`, its `tasks` and `confirmed_by`.
`queue_proposals.<id>` shows `person`, `tasks`, `basis` and `state`:
`proposed`; `dismissed` once dismissed (`dismissed_by`); `confirmed` once a
`queue.confirmed` names it, even after a dismissal (`confirmed_by`, the
first). `replaced_by` names the first later `queue.proposed` of the same person
that has it in its causal history.

`queue_orders.<person>` is the order the queue algorithm `queue/1` gives the
person at that point of the log, absent when it is empty:

1. Candidates: the tasks of initiatives not cancelled where the person holds
   `dev` (in the team or the initiative) that are `open`, or `in_progress` with
   a session started for the person (an `actor.person` equal to the person's);
   minus the tasks of another person's queue (`queues.<other>.tasks`). A task
   with a confirmed dependency on a task neither done nor deployed is
   `blocked`, so it is never a candidate.
2. Order: the `in_progress` candidates first; then by the priority of their
   initiative: integers first, ascending (1 before 2), then labels (strings) in
   Unicode code point order; then by the number of tasks each one unblocks,
   most first: the tasks that are not done, deployed or cancelled and reach it
   through confirmed dependencies (`from` to `to`) between such tasks; then in
   the order of their `task.created`.

A `queue.proposed` whose `basis.algorithm` is `queue/1` is reproduced when,
projecting the events in the causal history of `basis.events` (those events
and their ancestors), `queue_orders.<person>` (`[]` when absent) equals its
`tasks`. Anyone holding the log can check it; an algorithm a reader does not
know is not checked.

**Decisions.** A decision is `proposed` until its first transition and
`conflicted` while concurrent transitions are not resolved. Otherwise its last
transition in canonical order decides: `rejected` after a rejection, `signed`
after a signature, and after a supersession `superseded` once its `by` has a
signature anywhere in the log (`superseded_by` names `by`), `signed` until then
(`pending_by` names `by` while it has no transition; a rejected `by` never takes
over). `choice` is the choice of the last signature of a
signed or superseded decision. `replaces` lists the decisions whose
`superseded_by` or `pending_by` names the decision, in the order of those
supersessions.

`returns_to` is the `returns_to` of a return (section 6, "Returns"), absent on
other decisions. `reverted_by` lists the returns, in the order of their
proposal, whose `implementation` is `done` and whose `commit` anchors name
(same `repo` and `sha`) the `merge_commit` of a merged PR of a task that
implements the decision and is not cancelled; `[]` when there are none.

**Rules.** `rules` lists every rule version: `rule`, `scope` (that of the
`rule.defined`, or the decision's), `origin` (`rule.defined` or
`decision.proposed`), `in_force` and, for a retired rule, `retired_by` (the
first `rule.retired` of it in canonical order). A decision with rules on its
alternatives has as `rule` the rule of the alternative its `choice` names, or
the one all its concurrent signatures choose, and none while nothing is
chosen, when the chosen alternative carries none, or when concurrent
signatures choose different rules. A decision's rule is in force while the
decision's state is `signed`, or `conflicted` with signatures only that choose
the same rule: a proposed, rejected or superseded decision, or one conflicted
with a rejection or a supersession, enforces nothing.

`gates.<id>` shows `point`, `rules` (as listed), `strict`, `evaluators`,
`enforces` (the versions the gate enforces now, section 8: each listed version
in force, a superseded decision's replaced by the decision at the end of its
`superseded_by` chain, sorted) and, with `replaces`, the gate it replaces; a
replaced gate lists in `replaced_by` the gates that replace it, in canonical
order.

The evidence rules of a gate are evaluated on a target against the state. An
evidence rule holds on each PR of the target: a PR target, or each PR of a task
target that counts (open or merged, not closed without merge). On a PR it
reads the evidence anchored to one of the PR's commits, in canonical order
(`prs.<key>.evidence`; a PR the log does not show has none). The PR's commits
are all its `commit` anchors and its merge commit: evidence on an earlier
commit of the PR counts, and so does evidence on the merge commit, such as CI
on the base branch after the merge. Evidence recorded on a task alone, with no
commit of its PRs, is not read. A re-run of an evaluation that lists
`evidence` reads only that evidence.

- `requires_evidence` (`evidence_kind`, a catalog `evidence.kind`; `result`, a
  string; `workflow`, optional, a non-empty string): on each PR, the PR's
  evidence of that kind is grouped by `(repo, workflow)`, and the latest of each
  group has that result. Evidence whose result is `cancelled` is not read: the
  latest of a group is its latest evidence with another result, and a group
  whose evidence is all `cancelled` is no group. A missing `repo` or `workflow`
  is a value of its own: evidence recorded without a workflow is one more
  group. With `workflow`, only the evidence of that workflow is read.
- `threshold` (`source`, a non-empty string; `metric`, `new`, a level of
  `analysis.level` or `new.<level>`; `op`, one of `<`, `<=`, `==`, `!=`, `>=`,
  `>`; `value`, an integer): on each PR, the latest `analysis` evidence with that
  `source` has the metric (`new`, that level in `counts`, or for `new.<level>`
  that level in `new_counts`), and the metric compared to `value` with `op`
  holds.

A rule that does not hold gives a violation for each fact that breaks it:
`{rule, kind, reason, anchors}` with `rule` its version and `kind` its kind.
`reason` is `missing` for a PR without such evidence (anchored to the PR, a
`pr` anchor), for a task without a PR that counts (no anchor), or when the
latest evidence has no such metric; `result` or `threshold` otherwise. A
violation about an evidence adds `evidence` (its id) and, for `result` and
`threshold`, `found` (its result, or the metric), and its `anchors` are the
anchors among that evidence's `refs`. Equal violations (an evidence on a
commit of two PRs) are given once. A rule of a kind the evaluator does not
know gives a violation with `reason` `unknown_kind`: it blocks until a node
that knows the kind evaluates the gate. A rule without the
fields of its kind (an event stored before they were checked on receipt)
gives `invalid_rule` (and its `kind` if it has one). `must_not_depend`,
`only_via` and `layers` are evaluated by the scanner, whose violations are
added as given: `{rule, kind, reason, from, to, references, anchors}`, with
`reason` `reference` (or `invalid_rule` for a rule whose patterns it cannot
read, with only `rule`, `kind`, `reason` and `anchors`), `from` and `to` the
nodes the patterns name (a file, `external:<name>` or `symbol:<symbol>`),
`references` the number of references between them, and, for `layers`,
`from_layer` and `to_layer` (indexes into `order`). The evaluation's
`rule_versions` are the gate's `enforces`; its `evidence` lists, sorted, the
evidence its rules read (for each rule and PR, the latest evidence of each
group, or of its source); its violations are sorted by their canonical form;
its result is `passed` without violations and `failed` otherwise.

**Organizations and projects.** In a team log, `team` shows its `id`, `name`,
`created_by`, `event`, `webauthn_origins`, `webauthn_rp_ids` (once an RP ID is
added, in the order added), `repos` (linked, sorted) and, once
linked to an organization, `organization` and `project_event`. An
organization log shows `organization` with the first five fields of `team`,
and no `team`. `projects.<project>` shows `event` (its `project.created`),
`name`, `repos` (sorted), `log`, `state` (`active` or `archived`) and
`archived_by`. `replicas.<event id>` shows every valid replica's `type`,
`organization` and `event`, for a node to check against the organization log.
Roles at scope `organization` are listed under `roles.<person>.organization`.

**Conflicts.** Kinds: `queue_concurrent`, `decision_concurrent`,
`role_revoked_concurrently`, `gate_disputed` (evaluations of the same inputs
that do not agree, section 8). A queue or decision conflict is resolved by
the first later confirmation or supersession that has both events in its
causal history. Role conflicts are not resolved automatically.

`gate_results.<gate>.<target>` is the latest evaluation of the gate and target
that counts (on a gate with `evaluators`, one of theirs; on any other, any),
with its `result`. A gate dispute is one conflict per inputs, with every
evaluation of those inputs, the target's key and the `signals` that name one
of its evaluations (canonical order); it is resolved as section 8 says, and
while it is not, the target's result for the gate is `disputed` (naming the
latest evaluation that counts, or the latest of the gate and target when none
counts). Its scope is the scope the gate's listed rule versions share, and
`team` when they share none. A dispute on a replaced gate stays listed but
needs no signal.

The signal a node raises for an open dispute that no signal names: one
`signal.raised` per such dispute, severity 2, the dispute's scope, its
evaluations in `evaluations`, and as anchors the `pr` and the `commit`
evaluated for a PR target, or the `task` for a task target.
