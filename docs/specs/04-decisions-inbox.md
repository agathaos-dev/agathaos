# Spec 04 — decisions, inbox, passkey signing

## Decision lifecycle

```
decision.proposed (agent or person)
   ├── decision.signed   (person, decider)  -> in force
   │       └── decision.superseded (person, decider; original, by = a new decision.proposed)
   │               └── decision.signed of `by` -> original superseded, new in force
   └── decision.rejected (person, decider)
```

`decision.proposed.data`:

```json
{
  "subject": "How payments retries are scheduled",
  "alternatives": [
    {"id": "a", "title": "Exponential backoff in the worker"},
    {"id": "b", "title": "Delayed queue in Redis"}
  ],
  "recommended": "a",
  "scope": "sha256:...",
  "anchors": [{"kind": "symbol", "repo": "github.com/org/api", "symbol": "...", "commit": "..."}],
  "rule": {"kind": "must_not_depend", "from": "src/payments/**", "to": "src/inventory/**"}
}
```

`scope` is a plain string: `"team"` or the id of an initiative.
Reasoning, context and the thread summary go into separable `content`.
`rule` is optional; when a decision carrying a rule is signed, the projection
treats the rule as defined (no separate `rule.defined` needed). Its version is
the id of the `decision.proposed`; it stops being in force when a new decision
supersedes the decision, and the new decision's rule is another version (SPEC
section 8, "Rules"; decision 0069). Instead of `rule`, alternatives given as
objects may each carry a `rule`: the signed alternative's is in force, and an
alternative without one declines it (decision 0097):

```json
"alternatives": [
  {"id": "a", "title": "Payments never import inventory",
   "rule": {"kind": "must_not_depend", "from": "src/payments/**", "to": "src/inventory/**"}},
  {"id": "b", "title": "No rule for now"}
]
```

`decision.signed.data`: `{"proposal": id, "choice": "a"}` plus optional reason in content.

A return to a decision (decisions 2b48a131, 1b7ac920 and fc58f2d8; decision
record 0196) is a `decision.proposed` that carries `returns_to`, the id of a
decision signed in its causal history (SPEC section 6, "Returns"), and a
`commit` and a `pr` anchor per merge to revert, newest first: every merge after
that decision's point (decision record 0195):

```json
{
  "subject": "Return to decision 2b48a131: Returning to a decision",
  "alternatives": ["Revert the 2 merges after the point of decision 2b48a131"],
  "recommended": 0,
  "scope": "team",
  "returns_to": "sha256:2b48a131...",
  "anchors": [
    {"kind": "commit", "repo": "github.com/org/api", "sha": "..."},
    {"kind": "pr", "repo": "github.com/org/api", "number": 140},
    {"kind": "commit", "repo": "github.com/org/api", "sha": "..."},
    {"kind": "pr", "repo": "github.com/org/api", "number": 139}
  ]
}
```

A person drafts it from the node (`POST /api/t/{team}/decisions/{id}/return`,
spec 02) with its `decision.signed` and a `task.created` implementing it whose
brief is the revert plan, and signs the three with one passkey prompt. It needs
`decider` in the team and `dev` in the task's initiative; agents never propose
a return (invariant 5), and the generic drafts route refuses `returns_to`. An
agent session runs the plan on a branch and opens a PR that a person merges
through the merge gate; nothing force-pushes or resets. The projection shows
`decisions.<id>.returns_to`, and `reverted_by` on each decision whose tasks'
merge commits a return names, once the return's implementation is done; the
decision graph draws `returns_to` and `reverts` edges.

## Inbox

`GET /api/t/{team}/inbox/{person}` returns items ordered by severity, then age:

| Item | Shown to | Action |
| --- | --- | --- |
| Signal raised | Deciders of scope; a dispute signal leaves once its disputes are resolved (decision 0101) | Handle (`signal.handled`) |
| Conflict | Admins/deciders of scope | Resolve with a decision |
| Decision proposed | Deciders of scope | Sign one alternative, reject, or ask (comment in content) |
| Queue proposal | Queue owner and deciders | Confirm or reorder and confirm |
| Dependency proposal | Deciders | Confirm or dismiss |
| Task proposal | Devs of initiative | Create task from it or dismiss |
| Rule violation needing waiver | Deciders of the scope of the rules violated | Supersede the decision or leave the change blocked |

Each item shows its anchors, the evidence attached and, for code anchors, the
current location resolved through the code index.

As built (phase 4): items, recipients and order are computed by core's
projection (State `inbox`, `docs/specs/01-core.md`); the node filters by
person. Readings of this table: spec question 0007, Agatha decision
`sha256:d6d1cea9…` (dismissals since decision 0118). The current location of
code anchors needs the code index (phase 5); items show anchors as recorded.

As built (web inbox, decision 0054): the web app's home lists these items. A
proposed decision is signed for one alternative or rejected, a signal is
handled with a description of what was done, and a task proposal becomes a
task: each action asks the node for a person draft, which the person signs on
the Sign page with the passkey flow below. Asking, dismissing and the actions
of the other kinds are not built yet (spec question 0010, Agatha decision `sha256:5d7efb7f…`).

As built (Decision view, decision 0058): a proposed decision and a
`decision_concurrent` conflict link from the inbox to the decision's page,
`/t/{team}/decisions/{id}`. There a decider signs an alternative or rejects a
proposed decision, and supersedes a decision in force with another
alternative; each action is a person draft signed on the Sign page, which
links back to the decision. The page shows the transitions as a supersession
chain computed by core (`decisions.<id>.supersedes`). A conflicted decision is
not acted on from its page yet (spec question 0011, resolved).

As built (proposals, decision 0118): a queue proposal item names its
`person`, a proposal item lists what the person may sign on it (`actions`, from
core's `proposal_actions`) and the titles of the tasks it names. A queue
proposal is reordered (drag or arrows) and confirmed with `queue.confirmed`,
which lists exactly its tasks; a dependency proposal is confirmed with
`dependency.confirmed`; any proposal is dismissed with `proposal.dismissed`. A
queue proposal leaves the inbox once confirmed, dismissed or replaced by a later
proposal of the same person; a dependency or task proposal once confirmed,
accepted or dismissed. A confirmed dependency is withdrawn with
`dependency.withdrawn` from the CLI (`agatha dependency withdraw`).

As built (lists of proposals, decision e0e7a851): the open dependency proposals
of one initiative and one proposer are one item, "Confirm N dependencies
proposed in I", with "Confirm all N" and "Dismiss all N", and in its details
each dependency by its tasks with a box to pick some and confirm or dismiss
those. Each action drafts one `dependency.confirmed` or `proposal.dismissed`
per 256 dependencies, listed in `proposals`; the Sign page signs up to 32 such
drafts with one passkey prompt and shows every dependency each one lists.

As built (signals and conflicts, decision 0062): a signal shows who raised it
(`raised_by`, from core) with its severity, reason and anchors, and is
handled with a description of what was done. A conflict shows its kind, its
events as recorded and the action core says resolves it: supersede the
decision with one alternative (also from its Decision view), or confirm one
of the two concurrent queues again. A role conflict, a disputed gate
evaluation and a decision conflict that includes a rejection have no action:
the inbox says so (spec question 0013, Agatha decision `sha256:24a343ab…`).

## Passkey signing flow (web)

1. Web builds the unsigned person event (body without `id`, `signature`).
2. `POST /api/t/{team}/webauthn/sign/options` with the body: node computes canonical bytes,
   `id`, `M`, challenge = SHA-256(M), and returns WebAuthn request options with the
   person's registered credential ids, `userVerification: "required"`.
3. Browser `navigator.credentials.get(...)`.
4. Web assembles `signature = {scheme: "webauthn-es256", key, value, authenticator, client}`
   and `POST /api/t/{team}/events`.
5. Node runs the structural check, including UP and UV flags and origin.

Registration: `team.created` and `key.registered` for presence keys use WebAuthn
registration; the public key (COSE → raw P-256) is stored in `data.public_key`.

As built (batch signatures, decisions 0106 and 0113): the Sign page signs
several drafts with one passkey prompt (`webauthn-es256-batch`).

1. The person checks drafts on the Sign page. A batch is drafts of one team,
   signed in the order they were made, with every unsigned draft they need
   (docs/decisions/0190): checking a draft checks the ones it needs, and
   unchecking one unchecks the ones that need it. Drafts that are not ready, of a
   type a batch never signs (`team.created`, `person.added`, `key.*`, `role.*`),
   that need such a draft, or that need 32 or more drafts cannot be checked; a
   batch holds at most 32. A
   count line says "N drafts, one passkey prompt".
2. "Review and sign" replaces the list with every checked draft in signing
   order: type, the draft's words (docs/decisions/0169), team, data rows with the titles the node adds,
   warnings, and decrypted content when the node attaches it.
3. `POST /api/t/{team}/webauthn/sign/batch/options {drafts}`: the node checks
   the batch and returns request options whose challenge is SHA-256(M_B) of the
   sorted ids.
4. The page computes that challenge itself with WebCrypto from the ids it shows,
   and calls `navigator.credentials.get` only if it is the node's.
5. `POST /api/t/{team}/drafts/batch/signature`: the node stores the events in
   signing order with the same signature object and stops at the first invalid
   one; that draft and the ones after it stay drafts. The page lists a result
   per draft.

One draft checked is signed with `webauthn-es256`, as before. Each event of a
batch verifies alone (SPEC section 3).

As built (P15.3, decision 0153): each draft says in one sentence what signing
it does (`web/src/explain.ts`, every person event type in en, es and pt-BR);
its data rows and content are one click away. The page shows the origin its
passkeys sign at and groups the drafts: those one prompt can sign together, by
team, with "Sign these N together"; an invitation (a person and the roles
drafted for them right after, record 0163), with "Approve the invitation";
other access events and log creations, one prompt each, with the reason; and drafts whose `origins` (where a page may
sign them) lack the page's origin, with a link there. After a signature it lists
each draft signed on the visit with its result and sentence, then what is left
or "Nothing pending. Agatha is still watching."

As built (P15.14, decision bc23c925, record 0162): drafts follow the person.
A node whose team config names the person's hosted account (`agatha account
set <origin>`) pushes the drafts it builds for its person there and mirrors the
account's chain (`agatha_node.account`): the hosted page, on any device signed
in to the account, lists and signs them one by one or in a batch, with the
same ids. The signed event reaches the node through the log; drafts signed or
discarded at the account leave the node, drafts made at the account or on
another node arrive, and a discard on the node is made at the account, which
rebuilds the later drafts. The node's Sign page shows a kept draft under "Kept
by your account" with a link to sign it there, instead of "Signed at another
address". A local-only person keeps drafts on their node as before. Drafts
never enter the log unsigned.

As built (Settings, decision 0066): a person adds a second passkey from the
Settings page, in the same browser or on another device through a one-use
link; the options exclude the person's passkeys already registered, and a
passkey already registered signs the new `key.registered`. Another member's
passkey is created through an invitation link that reaches only that
registration; an admin signs its `key.registered` (the first passkey of a
person cannot sign its own registration). Revocations are drafts signed like
any other, after the warnings core computes.

As built (pilot B1, decisions 0129 and 0130): a person creates their first
passkey on their own node (`agatha key request --presence`). An admin
registers it from the request token after comparing its fingerprint, which
the Sign page shows for every passkey registration. A node with no passkey
of the draft's person in its map asks the browser for any discoverable
credential (`allowCredentials: []`). It accepts one that names a registered,
unrevoked presence key of that person, and keeps it once the signed event is
stored valid.

## Tests

- Vectors with recorded WebAuthn assertions (generated with a software
  authenticator in tests, e.g. a virtual authenticator in Playwright).
- Assertion without UV flag is rejected.
- Challenge from another event is rejected.
- Supersession chain resolves "decision in force" correctly after three supersessions.

As built (supersession chain, decision 0064): a decision is superseded by a
new decision (`decision.superseded.data.by`), which takes over once signed;
until then the original stays in force. The Decision view shows the chain of
decisions, each linked, the one in force marked. A decider supersedes a
decision from its page with a new proposal (two person drafts: the proposal,
then the supersession) or with a decision already proposed, by an agent for
example; then signs the new decision from its page. `agatha decision
supersede` does the same from the terminal. Agents propose; only people
supersede (invariant 5). A conflict of a signature and a rejection is resolved
by a supersession; the inbox sends a decision conflict to the decision's page.
