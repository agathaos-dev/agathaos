"""Draft and passkey routes of the node API (docs/specs/04-decisions-inbox.md).

The web page signs person drafts made by the CLI (`agatha_node.drafts`) or,
for the actions of its inbox, Decision and Task views, by the node at its
request (`agatha_node.inbox`, decisions 0054, 0058 and 0060); it never builds
an event body.
Routes, all behind the API token or an account session (`agatha_node.access`),
except the entry-code exchange and the invitation routes:

    POST   /api/web/session                    {code}: a one-use entry code from
                                                `agatha open` -> a local account
                                                session of the node's person, in an
                                                HttpOnly cookie (decision ec1fecee)
    GET    /api/drafts                         drafts of every team, and team creations
    POST   /api/t/{team}/drafts                {type, data, brief?}: a draft acting on an
                                                open inbox item of this node's person,
                                                superseding a decision in force,
                                                cancelling or updating a task, updating
                                                an initiative's brief, or changing
                                                members, roles, keys or gates from
                                                Settings; `brief` (a task's or an
                                                initiative's brief, a proposal's
                                                rationale) is sealed into its content
    DELETE /api/drafts/{id}                    discard (and rebuild the later drafts)
    POST   /api/webauthn/register/options      {team}: passkey creation options
    POST   /api/webauthn/register/verify       {team, credential_id, client, authenticator,
                                                public_key}: binds the credential
    POST   /api/webauthn/sign/options          {draft}: assertion options, challenge SHA-256(M)
    POST   /api/drafts/{id}/signature          {credential_id, client, authenticator,
                                                signature}: the signed person event
    POST   /api/t/{team}/webauthn/sign/batch/options
                                               {drafts}: assertion options for several
                                                drafts, challenge SHA-256(M_B)
    POST   /api/t/{team}/drafts/batch/signature
                                               {drafts, credential_id, client,
                                                authenticator, signature}: the signed
                                                events, stored in order (`agatha_node.batch`)
    POST   /api/t/{team}/invitations           {person}: a one-use invitation link
    GET    /api/t/{team}/invitations           each person's latest: sent, used or expired
    POST   /api/t/{team}/key-requests          {token, matches}: a request token's person,
                                                key and fingerprint; with `matches`, the
                                                `key.registered` draft (Add a server)
    POST   /api/web/invitation                 {code} -> an invitation session token
    POST   /api/invitation/register/options    (invitation session) creation options
    POST   /api/invitation/register/verify     (invitation session) binds the credential;
                                                for a key request, returns its token

`/api/t/{team}/webauthn/...` are the same routes for a team on this node. A
team creation has no team on this node yet, so its routes take the team in the
body; its signature, once valid, founds the team (`agatha_node.team.found`).

A registration for a team on this node drafts `key.registered` of a presence
key, signed by this node's person: their own second passkey, or, through an
invitation, the passkey of another member, which only an admin may sign
(decision 0066). The node's credential map learns the credential at once; it
signs only once its `key.registered` is in the log. A key request (decision
0129) registers nothing here: the node keeps the credential and answers the
request token, from which an admin drafts the `key.registered` on their node.

A passkey registered through another node is learned from the log (decision
0130). When the map holds no passkey of the draft's person but the log does,
the sign options list no credential, so the browser offers the discoverable
ones. An unknown credential id is accepted only if it names a registered,
unrevoked presence key of that person (`webauthn.key_id_for_credential`). The
event is then signed with that key, core verifies it against the public key of
the key's registration, and the map keeps the credential only once the event
is stored valid.

On a hosted node (docs/decisions/0139) every route acts for the person signed
in to the team (`agatha_node.login`): their drafts only, drafts made in their
name, their passkeys, invitations signed by them. Ceremonies run at the hosted
origin, which must be one of the team's WebAuthn origins, and no code opens a
web session. A key request may be made there for any person of the team: it is
how a person gets a passkey for the hosted origin, registered with a passkey
that works elsewhere. A person signed in by email with no passkey in the team
creates their first one through the team's registration routes: its
`key.registered` is drafted for the admin who invited them (decision 9fbbca7d,
`agatha_node.invites`), and once that signature registers it, the person's
drafts are rebuilt on top of it so it can sign them.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext
from dataclasses import dataclass, field
from typing import Any

from agatha_core import decision_graph
from agatha_core.crypto import rp_id_for_origin
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.ids import batch_challenge
from agatha_core.members import person_actions, presence_keys
from agatha_core.validate import Status
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from agatha_node import (
    batch,
    drafts,
    gates,
    inbox,
    invites,
    keyrequest,
    members,
    replicas,
    returns,
    webauthn,
)
from agatha_node.access import (
    CODE_TTL_MS,
    AccountSessions,
    Invitation,
    InvitationSessions,
    bearer_token,
    invitation_states,
    issue_invitation,
    redeem_code,
    redeem_invitation,
)
from agatha_node.account import AccountError
from agatha_node.config import Config, ConfigError, Credential, Home
from agatha_node.content import Content
from agatha_node.login import registered_public_key, set_cookie
from agatha_node.sync import SyncError
from agatha_node.team import TeamNode, check_new_team, found, fresh_state, log_header, team_header
from agatha_node.team import team_doc as shared_team_doc

STATUS_CODES = {Status.VALID: 201, Status.PENDING: 202, Status.INVALID: 422}
CEREMONY_TTL_S = 300.0
MAX_CREDENTIAL_ID = 1023  # bytes (WebAuthn L3, section 4, "Credential ID")
PASSKEY_NAME_MAX = 64


class CodeIn(BaseModel):
    code: str


class TeamIn(BaseModel):
    team: str | None = None


class RegistrationIn(BaseModel):
    team: str | None = None
    credential_id: str
    client: str
    authenticator: str
    public_key: str
    # A label people recognize the passkey by (default: browser and OS); node-local.
    name: str | None = Field(default=None, max_length=PASSKEY_NAME_MAX)


class KeyRequestIn(BaseModel):
    token: str
    # The admin compared the fingerprint with the one the person's node shows.
    matches: bool = False


class DraftIn(BaseModel):
    draft: str


class PersonIn(BaseModel):
    person: str


class ActionIn(BaseModel):
    type: str
    data: dict[str, Any]
    brief: str | None = None


class ReturnIn(BaseModel):
    """A return to a decision: its task goes to `initiative`, by default the decision's
    first (decision record 0196)."""

    initiative: str | None = None


class AssertionIn(BaseModel):
    credential_id: str
    client: str
    authenticator: str
    signature: str


class BatchIn(BaseModel):
    drafts: list[str]


class BatchAssertionIn(AssertionIn):
    drafts: list[str]


@dataclass
class _Ceremony:
    challenge: bytes
    expires: float


@dataclass
class _Target:
    """Whose passkey is registered, who signs its registration, and for which origins."""

    team: str
    person: str
    origins: list[str]
    label: str
    pending: drafts.Draft | None
    signer: str = ""
    exclude: list[str] | None = None  # credential ids of the person's passkeys in the team
    attachment: str | None = None
    request: bool = False  # a key request: an admin registers it on another node
    rp_ids: list[str] = field(default_factory=list)  # the team's RP IDs (SPEC section 6)


class _ChainLocks:
    """One lock per (team, person): a person's drafts in a team form one chain."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._locks: dict[tuple[str, str], threading.Lock] = {}

    @contextmanager
    def held(self, *chains: tuple[str, str]) -> Iterator[None]:
        """Hold the locks of `chains`, taken in one order so two callers never wait on
        each other."""
        with self._lock:
            locks = [self._locks.setdefault(c, threading.Lock()) for c in sorted(set(chains))]
        with ExitStack() as stack:
            for lock in locks:
                stack.enter_context(lock)
            yield


def add_routes(
    app: FastAPI,
    home: Home,
    config: Callable[[], Config],
    open_team: Callable[[str], AbstractContextManager[TeamNode]],
    logins: AccountSessions,
    draft_access: Callable[[Request], None],
    now_ms: Callable[[], int],
    acting: Callable[[Request, str], str | None],
    links: invites.EmailLinks | None = None,
) -> _ChainLocks:
    """Add the routes; the chain locks they take, which other routes that draft for a
    person take too (`agatha_node.clickup`)."""
    access = [Depends(draft_access)]
    ceremonies: dict[tuple[str, str], _Ceremony] = {}  # (team, person) -> registration
    invited = InvitationSessions()
    # One signature, discard or new draft at a time per person's chain in a team, so
    # one person's signature never waits for another's (`drafts.team_lock` orders
    # the files across processes); registrations and team creations one at a time;
    # the config's credentials written by one thread at a time (docs/decisions/0184).
    chains = _ChainLocks()
    registering = threading.Lock()
    config_lock = threading.Lock()

    def team_doc(team: str) -> dict[str, Any] | None:
        return shared_team_doc(home, config(), team, now_ms)

    def hosted() -> bool:
        return config().hosted is not None

    def person_for(request: Request, team: str) -> str:
        if team not in config().teams:
            raise HTTPException(404, f"team {team} is not on this node")
        person = acting(request, team)
        if person is None:
            raise HTTPException(401, "sign in with your passkey")
        return person

    def ceremony_origin(doc: dict[str, Any]) -> str:
        """The origin of a passkey ceremony: the hosted origin, or the team's first."""
        origins = [str(o) for o in log_header(doc)["webauthn_origins"]]
        origin = config().hosted
        if origin is None:
            return origins[0]
        if origin not in origins:
            raise HTTPException(409, f"{origin} is not a WebAuthn origin of this team")
        return origin

    def rp_ids_of(doc: dict[str, Any] | None) -> list[str]:
        """The team's RP IDs, in the order added (`team.rp_id_added`)."""
        return [str(r) for r in log_header(doc or {}).get("webauthn_rp_ids", [])]

    def ceremony_origins(doc: dict[str, Any]) -> list[str]:
        """Where a registration may be made: every origin of the team on a local node,
        the hosted origin alone on a hosted node; the first one names the RP ID."""
        if config().hosted is None:
            return [str(o) for o in log_header(doc)["webauthn_origins"]]
        return [ceremony_origin(doc)]

    def described(
        draft: drafts.Draft,
        docs: dict[str, Any] | None = None,
        chain: list[drafts.Draft] | None = None,
    ) -> dict[str, Any]:
        """A draft for the page; a brief or rationale it carries, or the brief of the
        proposal it accepts, decrypted (every caller is behind `draft_access`, but for
        the invitation's `key.registered`, which carries none). `chain`: the person's
        drafts in the team, when the caller has them."""
        docs = {} if docs is None else docs
        if draft.team not in docs:
            docs[draft.team] = team_doc(draft.team)
        doc = docs[draft.team]
        if doc is None or not drafts.carries_content(draft):
            out = drafts.summary(home, draft, doc, chain=chain)
        else:
            with open_team(draft.team) as node:
                out = drafts.summary(home, draft, doc, Content(node, doc), chain)
        name = passkey_name(draft)
        if name is not None:
            out["context"] = {**out["context"], "passkey_name": name}
        origins = signing_origins(draft, doc)
        return out if origins is None else {**out, "origins": origins}

    def passkey_name(draft: drafts.Draft) -> str | None:
        """The name a passkey registration's credential was given on this node, for
        the sentence the Sign page shows (decision 0153); none when unnamed."""
        data = draft.body["data"]
        if draft.body["type"] != "key.registered" or data.get("key_class") != "presence":
            return None
        named = (c.name for c in config().credentials.values() if c.key == data.get("key"))
        return next((n for n in named if n is not None), None)

    def signing_origins(draft: drafts.Draft, doc: dict[str, Any] | None) -> list[str] | None:
        """Where a page may sign the draft (an assertion's origin must be one of the
        team's, SPEC section 3), so the page can say where to sign a draft it cannot
        sign itself; none when this node cannot sign it at all."""
        if draft.pending_team:
            return [str(o) for o in draft.body["data"]["webauthn_origins"]]
        if doc is None or not log_header(doc):
            return None
        try:
            return ceremony_origins(doc)
        except HTTPException:
            return None

    def target(
        team: str | None, signer: str | None, invitation: Invitation | None = None
    ) -> _Target:
        """The acting person (`signer`), or the invited person, of a team or a team
        creation; an invitation's registration is signed by whoever invited."""
        if not team:
            raise HTTPException(422, "pass the team")
        if invitation is not None and invitation.request:
            return requester(team, invitation)
        pending = drafts.pending_team(home, team) if invitation is None and not hosted() else None
        if pending is not None:
            data = pending.body["data"]
            label = f"{pending.person} · {data['name']}"
            return _Target(
                team, pending.person, list(data["webauthn_origins"]), label, pending, pending.person
            )
        doc = team_doc(team)
        if doc is None or not log_header(doc):
            raise HTTPException(404, f"no team {team} on this node and no team creation for it")
        signer = invitation.invited_by if invitation is not None else signer
        if signer is None:
            raise HTTPException(401, "sign in with your passkey")
        person = signer if invitation is None else invitation.person
        if invitation is None and hosted() and links is not None and person in doc["persons"]:
            if not presence_keys(doc, person):
                return first_passkey(team, person, doc)
        if person not in doc["persons"] or not person_actions(doc, person, signer):
            raise HTTPException(403, f"{signer} cannot register a passkey of {person}")
        return _Target(
            team,
            person,
            ceremony_origins(doc),
            f"{person} · {log_header(doc)['name']}",
            None,
            signer,
            credentials_of(person, doc),
            "cross-platform" if person != signer else None,
            rp_ids=rp_ids_of(doc),
        )

    def first_passkey(team: str, person: str, doc: dict[str, Any]) -> _Target:
        """A person signed in by email, with no passkey yet, creates their first one when
        they first sign (decision 9fbbca7d): its `key.registered` is drafted for the
        admin who invited them, who signs it; it never signs its own registration."""
        assert links is not None
        waiting = invites.waiting_registrations(home, team, person)
        if waiting:
            raise HTTPException(
                409,
                f"your passkey waits for {waiting[0].person} to approve it"
                f" (draft {waiting[0].short})",
            )
        approver = invites.first_passkey_approver(doc, team, person, links)
        if approver is None:
            raise HTTPException(409, f"no admin of {team} can approve a passkey of {person}")
        return _Target(
            team,
            person,
            ceremony_origins(doc),
            f"{person} · {log_header(doc)['name']}",
            None,
            approver,
            credentials_of(person, doc),
        )

    def requester(team: str, invitation: Invitation) -> _Target:
        """This node's person, asking for a passkey that an admin registers elsewhere;
        on a hosted node, any person the request was made for.

        The person need not be in the log yet: the admin adds them with the key.
        """
        doc = team_doc(team)
        if doc is None or not log_header(doc):
            raise HTTPException(404, f"no team {team} on this node")
        person = invitation.person if hosted() else config().teams[team].person
        if invitation.person != person:
            raise HTTPException(403, f"this node acts for {person}, not {invitation.person}")
        return _Target(
            team,
            person,
            ceremony_origins(doc),
            f"{person} · {log_header(doc)['name']}",
            None,
            exclude=[cid for cid, c in config().credentials.items() if c.person == person],
            request=True,
            rp_ids=rp_ids_of(doc),
        )

    def find(draft_id: str, request: Request) -> drafts.Draft:
        """A draft the request may act on: on a hosted node, only the acting person's."""
        draft = drafts.find(home, draft_id)
        if draft is None or (hosted() and acting(request, draft.team) != draft.person):
            raise HTTPException(404, f"no draft {draft_id} on this node")
        return draft

    def signable(draft: drafts.Draft) -> None:
        if not draft.ready:
            raise HTTPException(409, "register the founder's passkey first")
        blocked = drafts.blockers(home, draft)
        if blocked:
            raise HTTPException(
                409,
                f"sign or discard draft {drafts.short_id(blocked[0])} first: this draft needs it",
            )

    def credentials_of(person: str, doc: dict[str, Any]) -> list[str]:
        """Credential ids on this node of `person`'s registered, unrevoked passkeys."""
        keys = doc.get("keys", {})
        return [
            cid
            for cid, c in config().credentials.items()
            if c.person == person
            and c.key in keys
            and keys[c.key].get("key_class") == "presence"
            and "revoked_by" not in keys[c.key]
        ]

    def credentials_for(draft: drafts.Draft) -> list[str] | None:
        """Credential ids on this node that can sign the draft; [] when the browser
        picks a passkey registered elsewhere; None when none can sign it."""
        if draft.pending_team:
            initial = draft.body["data"]["initial_key"]["key"]
            return [cid for cid, c in config().credentials.items() if c.key == initial] or None
        return allowed(draft.person, team_doc(draft.team) or {})

    def allowed(person: str, doc: dict[str, Any]) -> list[str] | None:
        """The `allowCredentials` of `person`'s signature: their passkeys on this node,
        or none listed, so the browser offers its discoverable ones, when only the log
        knows a passkey of theirs; None when they have no passkey that signs."""
        here = credentials_of(person, doc)
        if here:
            return here
        return [] if doc.get("keys") and presence_keys(doc, person) else None

    def registered_key(team: str, person: str, key: str) -> str | None:
        """The public key of `key` if the team's log holds it as a registered, unrevoked
        presence key of `person`, read from the event that registered it. A key revoked
        in the team's organization log is refused before its replica lands."""
        with open_team(team) as node:
            doc = fresh_state(node).doc
            entry = doc["keys"].get(key)
            if (
                entry is None
                or entry["key_class"] != "presence"
                or entry["person"] != person
                or "revoked_by" in entry
                or key in replicas.revoked_in_organization(node, doc)
            ):
                return None
            return registered_public_key(node, entry)

    def learnable(credential_id: str, person: str, team: str) -> Credential | None:
        """The credential of a passkey registered through another node: the key its id
        names, if that is a registered, unrevoked presence key of `person`. None otherwise."""
        try:
            size = len(b64url_decode(credential_id))
        except ValueError:
            return None
        if not 0 < size <= MAX_CREDENTIAL_ID:
            return None
        key = webauthn.key_id_for_credential(person, credential_id)
        public_key = registered_key(team, person, key)
        return None if public_key is None else Credential(key, person, public_key)

    def credential_of(credential_id: str, person: str, team: str | None) -> tuple[Credential, bool]:
        """The credential that signs for `person`, and whether it was learned from the
        log just now (`team` None: a team creation, which has no log yet). 403, before
        anything is stored, for a passkey that is not an active one of `person` in the
        team: the browser may offer any discoverable passkey (`allowed`)."""
        credential = config().credentials.get(credential_id)
        learned = False
        if team is not None and credential is None:
            credential = learnable(credential_id, person, team)
            learned = credential is not None
        elif team is not None and credential is not None:
            if registered_key(team, person, credential.key) is None:
                credential = None
        if credential is None or credential.person != person:
            raise HTTPException(403, f"this passkey is not one of {person}'s in this team")
        return credential, learned

    def learn(credential_id: str, credential: Credential) -> None:
        """Keep a learned credential: core stored an event it signed as valid."""
        with config_lock:
            current = home.load()
            current.credentials[credential_id] = credential
            home.save(current)

    def chain_of(draft: drafts.Draft) -> tuple[str, str]:
        return draft.team, draft.person

    def registered_for(draft: drafts.Draft) -> str | None:
        """The person whose passkey another person's signature just registered: their
        drafts, made before it, are rebuilt on top of it, so it can sign them."""
        data = draft.body["data"]
        if draft.body["type"] != "key.registered" or data.get("key_class") != "presence":
            return None
        person = str(data["person"])
        return person if person != draft.person else None

    def origin_of(draft: drafts.Draft) -> str:
        if draft.pending_team:
            return str(draft.body["data"]["webauthn_origins"][0])
        return ceremony_origin(team_doc(draft.team) or {})

    # -- related origins (SPEC section 3, "One RP ID") ---------------------------

    @app.get("/.well-known/webauthn")
    def well_known() -> dict[str, Any]:
        """On a hosted node whose host is a team's RP ID, the origins of the teams that
        added it, which browsers then let use it (WebAuthn L3, section 5.11)."""
        rp_id = rp_id_for_origin(config().hosted or "")
        origins: list[str] = []
        for team in config().teams:
            header = team_header(home, config(), team, now_ms)
            if rp_id is not None and rp_id in header.get("webauthn_rp_ids", []):
                origins += [str(o) for o in header["webauthn_origins"]]
        if rp_id is None or not origins:
            raise HTTPException(404, "this node is not the host of a team's RP ID")
        return webauthn.well_known(rp_id, origins)

    # -- session ------------------------------------------------------------

    @app.post("/api/web/session")
    def web_session(body: CodeIn, request: Request, response: Response) -> dict[str, Any]:
        if hosted():
            raise HTTPException(403, "this node is hosted: sign in with your passkey")
        if not redeem_code(home, body.code, now_ms()):
            raise HTTPException(
                401, "this link was used already or has expired: run the agatha command again"
            )
        token = logins.mint_local(device=request.headers.get("user-agent", ""))
        set_cookie(response, token, logins.ttl_s, f"http://{request.headers.get('host', '')}")
        return {"signed_in": True, "expires_in": logins.ttl_s}

    # -- drafts -------------------------------------------------------------

    @app.get("/api/drafts", dependencies=access)
    def list_drafts(request: Request) -> dict[str, Any]:
        """Every draft on a local node; on a hosted node, the acting person's in the
        teams they are signed in to, each team's chain read once (docs/decisions/0184)."""
        docs: dict[str, Any] = {}
        if hosted():
            found = []
            for team in sorted(config().teams):
                person = acting(request, team)
                if person is not None:
                    found += drafts.person_drafts(home, team, person)
        else:
            found = drafts.all_drafts(home)
        chains: dict[tuple[str, str], list[drafts.Draft]] = {}
        for d in found:
            if not d.pending_team:
                chains.setdefault((d.team, d.person), []).append(d)
        return {
            "node": config().node,
            "drafts": [described(d, docs, chains.get((d.team, d.person))) for d in found],
        }

    @app.post("/api/t/{team}/drafts", dependencies=access, status_code=201)
    def make_draft(team: str, body: ActionIn, request: Request) -> dict[str, Any]:
        person = person_for(request, team)
        with chains.held((team, person)), open_team(team) as node:  # no signature in between
            doc = fresh_state(node).doc
            check = members.check_action if body.type in members.ACCESS else inbox.check_action
            if body.type == gates.CONFIGURE:
                check = gates.check_action
            try:
                check(doc, person, body.type, body.data, drafts.person_drafts(home, team, person))
                if body.type in inbox.UPDATES and not body.data["changes"] and body.brief is None:
                    raise inbox.ActionRefused(422, "nothing to change: pass changes or a brief")
                draft = node.draft(body.type, body.data, body.brief, person, doc)
            except inbox.ActionRefused as exc:
                raise HTTPException(exc.status, str(exc)) from exc
            except drafts.DraftError as exc:
                raise HTTPException(422, str(exc)) from exc
        return {"draft": described(draft, {team: doc})}

    @app.post("/api/t/{team}/decisions/{decision_id}/return", dependencies=access, status_code=201)
    def make_return(team: str, decision_id: str, body: ReturnIn, request: Request) -> Any:
        """Draft a return to a decision (decision record 0196): its `decision.proposed`
        with `returns_to`, its `decision.signed` and the `task.created` whose brief is
        the revert plan, for the person to sign with one passkey prompt (`batch`, in
        signing order, through the batch routes). Needs `decider` and `dev`; 409 with a
        `reason` when there is nothing to revert."""
        person = person_for(request, team)
        with chains.held((team, person)), open_team(team) as node:  # no signature in between
            doc = fresh_state(node).doc
            try:
                plan, made = returns.draft(node, doc, person, decision_id, body.initiative)
            except decision_graph.UnknownDecision:
                raise HTTPException(404, f"no decision {decision_id}") from None
            except (decision_graph.NoPoint, returns.NothingAfter) as exc:
                return JSONResponse({"detail": str(exc), "reason": exc.reason}, status_code=409)
            except returns.ReturnRefused as exc:
                raise HTTPException(exc.status, str(exc)) from exc
            except drafts.DraftError as exc:
                raise HTTPException(422, str(exc)) from exc
        docs = {team: doc}
        return {
            "decision": decision_id,
            "initiative": plan["initiative"],
            "drafts": [described(d, docs) for d in made],
            "batch": [d.id for d in made],
        }

    @app.delete("/api/drafts/{draft_id}", dependencies=access)
    def discard_draft(draft_id: str, request: Request) -> dict[str, Any]:
        found = find(draft_id, request)
        with registering if found.pending_team else nullcontext(), chains.held(chain_of(found)):
            draft = find(draft_id, request)  # as it is now that the chain is ours
            if draft.pending_team:
                drafts.remove(home, draft)
                return {"discarded": [draft_id], "rebuilt": []}
            with open_team(draft.team) as node:
                try:
                    result = node.discard(draft)
                except AccountError as exc:
                    raise HTTPException(502, str(exc)) from exc
        return {
            "discarded": [d.id for d in result.discarded],
            "rebuilt": [{"from": old, "to": new.id} for old, new in result.rebuilt],
        }

    # -- registration ---------------------------------------------------------

    def register_options(
        team: str | None, signer: str | None, invitation: Invitation | None = None
    ) -> dict[str, Any]:
        who = target(team, signer, invitation)
        challenge = secrets.token_bytes(32)
        with registering:
            ceremonies[(who.team, who.person)] = _Ceremony(
                challenge, time.monotonic() + CEREMONY_TTL_S
            )
        options = webauthn.creation_options(
            who.origins[0],
            challenge,
            secrets.token_bytes(16),
            who.person,
            who.label,
            who.exclude,
            who.attachment,
            who.rp_ids,
        )
        return {"team": who.team, "person": who.person, "publicKey": options}

    def register_verify(
        body: RegistrationIn,
        team: str | None,
        signer: str | None,
        invitation: Invitation | None = None,
    ) -> dict[str, Any]:
        with registering:  # a founding signature may complete meanwhile: read the target inside
            who = target(team or body.team, signer, invitation)
            ceremony = ceremonies.pop((who.team, who.person), None)
            if ceremony is None or ceremony.expires < time.monotonic():
                raise HTTPException(409, "the registration expired: start it again")
            try:
                origin, point = webauthn.verify_registration(
                    origins=who.origins,
                    challenge=ceremony.challenge,
                    credential_id=body.credential_id,
                    client=body.client,
                    authenticator=body.authenticator,
                    public_key=body.public_key,
                    rp_ids=who.rp_ids,
                )
            except webauthn.RegistrationError as exc:
                raise HTTPException(422, f"passkey registration refused: {exc}") from exc
            key = webauthn.key_id_for_credential(who.person, body.credential_id)
            public_key = b64url_encode(point)
            name = (body.name or "").strip() or None
            with config_lock:
                current = home.load()
                current.credentials[body.credential_id] = Credential(
                    key,
                    who.person,
                    public_key,
                    name=name,
                    rp_id=webauthn.registered_rp_id(body.authenticator, origin, who.rp_ids),
                )
                home.save(current)
            if who.request:
                request = keyrequest.KeyRequest(who.team, who.person, key, public_key)
                return {"key": key, "request": request.to_doc()}
            if who.pending is not None:
                draft = drafts.with_initial_key(home, who.pending, key, public_key)
            else:
                with chains.held((who.team, who.signer)), open_team(who.team) as node:
                    draft = drafts.create(
                        home,
                        node.store,
                        who.team,
                        current.node,
                        who.signer,
                        "key.registered",
                        {
                            "key": key,
                            "key_class": "presence",
                            "person": who.person,
                            "public_key": public_key,
                        },
                        now_ms(),
                    )
        return {"key": key, "draft": described(draft)}

    @app.post("/api/webauthn/register/options", dependencies=access)
    def register_options_new(body: TeamIn, request: Request) -> dict[str, Any]:
        return register_options(body.team, acting(request, body.team or ""))

    @app.post("/api/t/{team}/webauthn/register/options", dependencies=access)
    def register_options_team(team: str, request: Request) -> dict[str, Any]:
        return register_options(team, acting(request, team))

    @app.post("/api/webauthn/register/verify", dependencies=access)
    def register_verify_new(body: RegistrationIn, request: Request) -> dict[str, Any]:
        return register_verify(body, None, acting(request, body.team or ""))

    @app.post("/api/t/{team}/webauthn/register/verify", dependencies=access)
    def register_verify_team(team: str, body: RegistrationIn, request: Request) -> dict[str, Any]:
        return register_verify(body, team, acting(request, team))

    # -- invitations ----------------------------------------------------------

    @app.post("/api/t/{team}/invitations", dependencies=access, status_code=201)
    def invite(team: str, body: PersonIn, request: Request) -> dict[str, Any]:
        doc = team_doc(team)
        if doc is None or not log_header(doc):
            raise HTTPException(404, f"team {team} is not on this node")
        signer = person_for(request, team)
        if body.person not in doc["persons"]:
            raise HTTPException(404, f"{body.person} is not a member of {team}: add them first")
        if not person_actions(doc, body.person, signer):
            raise HTTPException(403, f"{signer} cannot register a passkey of {body.person}")
        issued = now_ms()
        code = issue_invitation(home, issued, Invitation(team, body.person, signer))
        origin = ceremony_origin(doc)
        return {
            "person": body.person,
            "url": f"{origin}/invite#c={code}",
            "state": "sent",
            "issued_ms": issued,
            "expires_ms": issued + CODE_TTL_MS,
        }

    @app.get("/api/t/{team}/invitations", dependencies=access)
    def invitations(team: str, request: Request) -> dict[str, Any]:
        """The latest invitation of each person: sent, used or expired. Sending one
        again issues a new link; the person, their roles and drafts stay as they are."""
        signer = person_for(request, team)
        found = list(invitation_states(home, team, now_ms()).values())
        if hosted():
            found = [i for i in found if i["invited_by"] == signer]
        return {"invitations": list(found)}

    @app.post("/api/t/{team}/key-requests", dependencies=access)
    def key_request(team: str, body: KeyRequestIn, request: Request) -> dict[str, Any]:
        """A request token's person, key and fingerprint; once the admin says the
        fingerprint matches the one the person's node shows, the `key.registered`
        draft, as `agatha key register --presence` makes it (decision 0129)."""
        signer = person_for(request, team)
        try:
            parsed = keyrequest.parse(body.token)
        except keyrequest.RequestError as exc:
            raise HTTPException(422, str(exc)) from exc
        with chains.held((team, signer)), open_team(team) as node:
            doc = fresh_state(node).doc
            try:
                needed = keyrequest.check_registration(home, doc, team, parsed, signer)
            except keyrequest.RequestError as exc:
                raise HTTPException(409, str(exc)) from exc
            found = {
                "person": parsed.person,
                "key": parsed.key,
                "fingerprint": parsed.fingerprint,
                "phrase": parsed.phrase,
                "registered": not needed,
            }
            if not body.matches or not needed:
                return found
            waiting = [
                d
                for d in drafts.person_drafts(home, team, signer)
                if d.body["type"] == "key.registered" and d.body["data"] == parsed.data()
            ]
            try:
                draft = (
                    waiting[0]
                    if waiting
                    else node.draft("key.registered", parsed.data(), None, signer)
                )
            except drafts.DraftError as exc:
                raise HTTPException(422, str(exc)) from exc
        return {**found, "draft": described(draft, {team: doc})}

    @app.post("/api/web/invitation")
    def invitation_session(body: CodeIn, request: Request) -> dict[str, Any]:
        invitation = redeem_invitation(home, body.code, now_ms())
        doc = team_doc(invitation.team) if invitation is not None else None
        if invitation is None or doc is None or not log_header(doc):
            raise HTTPException(
                401, "this invitation was used already or has expired: ask for a new one"
            )
        # The page's own origin when the team lists it (a local node serves each).
        page = request.headers.get("origin")
        origins = ceremony_origins(doc)
        origin = page if page in origins and config().hosted is None else ceremony_origin(doc)
        return {
            "token": invited.mint(invitation),
            "expires_in": invited.ttl_s,
            "team": invitation.team,
            "name": log_header(doc)["name"],
            # What the passkey is for: it signs at this origin and its domain only.
            "origin": origin,
            "rp_id": webauthn.ceremony_rp_id(origin, rp_ids_of(doc)),
            "person": invitation.person,
            "invited_by": invitation.invited_by,
            "request": invitation.request,
        }

    def invitation_of(request: Request) -> tuple[str, Invitation]:
        token = bearer_token(request)
        invitation = invited.get(token) if token is not None else None
        if token is None or invitation is None:
            raise HTTPException(401, "open the invitation link again, or ask for a new one")
        return token, invitation

    @app.post("/api/invitation/register/options")
    def invitation_options(request: Request) -> dict[str, Any]:
        _, invitation = invitation_of(request)
        return register_options(invitation.team, None, invitation)

    @app.post("/api/invitation/register/verify")
    def invitation_verify(request: Request, body: RegistrationIn) -> dict[str, Any]:
        token, invitation = invitation_of(request)
        done = register_verify(body, invitation.team, None, invitation)
        invited.end(token)  # one passkey per invitation
        if "draft" not in done:  # a key request: an admin signs its registration elsewhere
            return done
        return {**done, "signer": done["draft"]["person"]}

    # -- signing --------------------------------------------------------------

    def sign_options(body: DraftIn, team: str | None, request: Request) -> dict[str, Any]:
        draft = find(body.draft, request)
        if team is not None and draft.team != team:
            raise HTTPException(404, f"no draft {body.draft} in team {team}")
        signable(draft)
        if draft.pending_team:
            assert draft.log_remote is not None
            try:
                check_new_team(home, draft.team, draft.log_remote)
            except (ConfigError, SyncError) as exc:
                raise HTTPException(409, str(exc)) from exc
        credential_ids = credentials_for(draft)
        if credential_ids is None:
            raise HTTPException(409, f"no passkey of {draft.person} is registered on this node")
        assert draft.id is not None
        rp_ids = [] if draft.pending_team else rp_ids_of(team_doc(draft.team))
        options = webauthn.request_options(origin_of(draft), draft.id, credential_ids, rp_ids)
        return {"draft": described(draft), "publicKey": options}

    @app.post("/api/webauthn/sign/options", dependencies=access)
    def sign_options_any(body: DraftIn, request: Request) -> dict[str, Any]:
        return sign_options(body, None, request)

    @app.post("/api/t/{team}/webauthn/sign/options", dependencies=access)
    def sign_options_team(team: str, body: DraftIn, request: Request) -> dict[str, Any]:
        return sign_options(body, team, request)

    @app.post("/api/drafts/{draft_id}/signature", dependencies=access)
    def post_signature(draft_id: str, body: AssertionIn, request: Request) -> JSONResponse:
        found = find(draft_id, request)
        held = [chain_of(found)]
        first = registered_for(found)  # whose drafts are rebuilt after it
        if first is not None:
            held.append((found.team, first))
        with registering if found.pending_team else nullcontext(), chains.held(*held):
            draft = find(draft_id, request)  # as it is now that the chain is ours
            signable(draft)
            credential, learned = credential_of(
                body.credential_id, draft.person, None if draft.pending_team else draft.team
            )
            event = drafts.signed_event(
                draft,
                {
                    "scheme": "webauthn-es256",
                    "key": credential.key,
                    "value": body.signature,
                    "authenticator": body.authenticator,
                    "client": body.client,
                },
            )
            if draft.pending_team:
                return founded(draft, event)
            with open_team(draft.team) as node:
                result = node.submit(event)
                if result.status is Status.VALID and not result.duplicate:
                    node.refresh()
                    if first is not None:
                        node.rebase(first)
            if result.status is not Status.INVALID:
                drafts.remove(home, draft)
            if learned and result.status is Status.VALID and not result.duplicate:
                learn(body.credential_id, credential)
        return JSONResponse(
            {
                "id": event["id"],
                "team": draft.team,
                "status": result.status.value,
                "reason": result.reason,
                "detail": result.detail,
                "duplicate": result.duplicate,
            },
            status_code=200 if result.duplicate else STATUS_CODES[result.status],
        )

    # -- batch signing (decision 0113) -----------------------------------------

    def planned(team: str, draft_ids: list[str], request: Request) -> batch.Batch:
        if team not in config().teams:
            raise HTTPException(404, f"team {team} is not on this node")
        try:
            return batch.plan(home, team, person_for(request, team), draft_ids)
        except batch.BatchRefused as exc:
            raise HTTPException(exc.status, str(exc)) from exc

    @app.post("/api/t/{team}/webauthn/sign/batch/options", dependencies=access)
    def batch_options(team: str, body: BatchIn, request: Request) -> dict[str, Any]:
        signing = planned(team, body.drafts, request)
        doc = team_doc(team) or {}
        credential_ids = allowed(signing.person, doc)
        if credential_ids is None:
            raise HTTPException(409, f"no passkey of {signing.person} is registered on this node")
        challenge = batch_challenge(signing.ids)
        origin = ceremony_origin(doc)
        docs = {team: doc}
        return {
            "drafts": [described(d, docs) for d in signing.drafts],
            "batch": signing.ids,
            "publicKey": webauthn.challenge_options(
                origin, challenge, credential_ids, rp_ids_of(doc)
            ),
        }

    @app.post("/api/t/{team}/drafts/batch/signature", dependencies=access)
    def post_batch_signature(team: str, body: BatchAssertionIn, request: Request) -> JSONResponse:
        with chains.held((team, person_for(request, team))):
            signing = planned(team, body.drafts, request)
            credential, learned = credential_of(body.credential_id, signing.person, team)
            signature = signing.signature(
                credential.key, body.signature, body.authenticator, body.client
            )
            with open_team(team) as node:
                outcomes = batch.submit(home, node, signing, signature)
            verified = [
                o.result
                for o in outcomes
                if o.result is not None and o.result.status is Status.VALID
            ]
            if learned and any(not r.duplicate for r in verified):
                learn(body.credential_id, credential)
        statuses = {o.result.status for o in outcomes if o.result is not None}
        worst = next(s for s in (Status.INVALID, Status.PENDING, Status.VALID) if s in statuses)
        return JSONResponse(
            {
                "team": team,
                "batch": signing.ids,
                "results": [o.to_doc() for o in outcomes],
            },
            status_code=STATUS_CODES[worst],
        )

    def founded(draft: drafts.Draft, event: dict[str, Any]) -> JSONResponse:
        try:
            outcome = found(home, draft, event, now_ms)
        except (ConfigError, SyncError) as exc:
            raise HTTPException(409, str(exc)) from exc
        result = outcome.result
        return JSONResponse(
            {
                "id": event["id"],
                "team": outcome.team,
                "status": result.status.value,
                "reason": result.reason,
                "detail": result.detail,
                "duplicate": False,
                "sync_error": outcome.sync_error,
                "drafts": [described(d) for d in outcome.drafts],
            },
            status_code=STATUS_CODES[result.status],
        )

    return chains
