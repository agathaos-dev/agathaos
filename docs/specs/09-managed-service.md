# Spec 09 — the managed service: boundary and scope

Status: proposed (decisions below). This spec says what the managed service is
and where it stops. It holds no proprietary implementation detail: that lives
in the private repository `<vendor>/agatha-cloud` (decision `bfcaf3d4…`).

| Decision | Subject |
| --- | --- |
| `sha256:898e4d4c…` | Open core: what exists today stays open; the service adds proprietary code on top |
| `sha256:3eba5b35…` | Open server: one organization; multi-organization tenancy is managed-only |
| `sha256:63cad4c5…` | Portal proprietary; roles and scope reads open |
| `sha256:fc728349…` | SSO proprietary; passkeys sign person events in every edition |
| `sha256:bfcaf3d4…` | Proprietary code in `<vendor>/agatha-cloud`, depending on open packages |
| `sha256:1b154f50…` | First customers: regulated companies, and consultancies and freelancers |
| `sha256:2cfaa3bf…` | Managed v1: organizations and projects, portal, SSO, per-developer billing |
| `sha256:41c05d08…` | The log stays in a git repository the customer owns |

## Editions

| | Open (agathaOS) | Managed (agatha-cloud) |
| --- | --- | --- |
| Event format, core, projection, node, web, scanner, integrations | yes | the same released packages |
| Server | one organization, N projects (spec 07) | many organizations (tenancy) |
| Login | passkeys | passkeys, and SSO (OIDC; SAML later) |
| Signing person events | passkeys only | passkeys only |
| Portal for clients and auditors | no (roles `observer` and `client` work in the web app and API) | yes, add-on |
| Billing | none | per developer, portal add-on |
| Operations | the customer runs it (runbook `docs/dogfood/hosted.md`) | The vendor runs it |
| Log source of truth | customer's git repositories | customer's git repositories |

The rule for any new feature: if a single organization needs it to govern its
own work, it is open. If it exists because many customers share one
deployment, or it is presentation for people outside the organization, or it
is identity-provider integration, it may be managed-only.

## What the managed service consumes from the open packages

It uses released versions, never a fork, and never recomputes state
(invariant 1):

- `agathaos-core`: validation, signatures, projection. The managed service
  reads state only through the projection.
- `agathaos-server` and `agathaos` (node): the API, hosted mode, passkey
  login, sync, ingestion, the `EventStore` protocol and its Postgres store.
- The web build (`web/dist`), served as is; the portal is a separate
  frontend.

Extension points the open server must expose (built in the open, phases 10
and 14, documented and tested there, used by agatha-cloud):

| Extension point | Used for |
| --- | --- |
| A login provider interface next to passkey login, returning a person of the organization | SSO |
| An organization resolver per request (host or path → organization) | tenancy |
| Per-organization storage configuration (database schema, data directory, secrets) | tenancy |
| A read API scoped by role (`observer`, `client`), the same the web app uses | portal |
| Seat counting from the projection: persons holding `dev` or `decider` in any project | billing |
| Health, metrics and structured logs without content | operations |

If the managed service needs something not in this list, the change is
proposed in agathaOS first.

## Tenancy

- A tenant is one organization (spec 08). The managed service hosts many; the
  open server hosts one.
- Isolation per organization: separate database schemas (already one schema
  per team in C3), separate data directories, separate deploy keys and forge
  tokens, separate encryption keys of the server's service person per
  organization. No query or cache spans organizations.
- The server joins each organization as a node of a service person with role
  `observer` (decision C0.3), registered by the organization's admin with a
  passkey. The vendor's staff hold no role in customer logs.
- Each organization's logs are git repositories the customer owns
  (decision `41c05d08…`); the service has push access through a deploy key the
  customer can revoke. Leaving the service = revoking the deploy key and
  running the open server or nodes against the same repositories.
- Origins: one WebAuthn origin per organization (`<org>.app.<domain>` or a
  custom domain), added to every project with `team.origin_added`.

## SSO

- OIDC first (authorization code with PKCE), SAML later; per-organization
  identity provider configuration.
- SSO opens a web session for a person already in the organization (matched
  by a verified claim the admin maps to a person). It never creates a person,
  grants a role or registers a key: those remain person events.
- Signing: every person event still needs a presence-key assertion (invariant
  4). An SSO session can view, draft and open the signing page; the passkey
  signs.
- Optional SCIM-style deprovisioning later: an IdP removal suspends web
  access at once and drafts `key.revoked`/`role.revoked` for an admin to sign.

## Portal

- Read-only views for people outside the building team: a client of a
  consultancy, an auditor of a regulated company.
- Shows what the roles allow and nothing else: `observer` reads the scope,
  including separable content; `client` reads the scope's tasks, decisions,
  evidence and states but not separable content (SPEC section 3: `client` does
  not read).
- Scope-read rules are enforced by the open server's role-scoped read API;
  the portal is presentation on top of it. A portal bug cannot widen access.
- Contents in v1: initiatives and tasks of the scope with their state,
  decisions in force with alternatives and signers, evidence summaries and
  gate results, the change-management report (spec 06) for a period, and
  verification instructions so an auditor can check the log with the open
  `agatha verify`.
- Access: portal users are persons of the organization with `observer` or
  `client` in a scope; they log in with a passkey or SSO.

## Billing and plans

- Unit: a *developer* is a person holding `dev` or `decider` in at least one
  project of the organization during the billing period. Observers and
  clients are not billed; agents, sessions and events are never metered.
- Portal: add-on per organization.
- Plans (names and prices are business decisions, not in this spec):
  - *Organization* plan for regulated companies: N projects, SSO, retention
    and backups stated per plan, the portal add-on for auditors.
  - *Practitioner* plan for consultancies and freelancers: a person working in
    several client organizations is billed once by the consultancy's plan
    across them, and the portal add-on is sold to show each client its
    project.
- Billing never writes to a log and never changes access to the log; an
  unpaid organization loses the hosted service, not its data, which stays in
  its git repositories.

## Operations

- Backups per organization (encrypted, off-provider; as in C4), restore
  drills, retention per plan.
- Audit log of access to the service (who logged in, what was read through
  the portal), kept outside the project logs.
- Separable-content custody: the service's wrapped scope keys per
  organization; suppression with a certificate of key destruction (spec 07).
- Upgrades follow released open packages; a release that changes the event
  format is deployed only after the spec PR is in a release.
- Status page, incident process and data-processing agreement are business
  operations, out of this spec.

## Not in the managed service

- No second source of truth for the log; no editing or deleting events.
- No signing on behalf of people; no node keys of customer persons.
- No proprietary change to the event format: an event a managed deployment
  writes must verify with the open `agatha verify`.
