"""Invitations and sign-in links on a hosted node (decisions 9fbbca7d and a1be013a,
docs/decisions/0161 and 0179).

An admin invites a person from Settings. The node drafts `person.added`
and `role.granted` for them, chained, which the admin approves on the Sign page
with one passkey prompt: an invitation batch (SPEC section 3, decision e8b629c5).
It keeps the invitation on the server and answers with its link, which the admin
copies and sends by any channel, and mails it when the admin gives an address. The
link opens an account session: the person reads their inbox and drafts with no passkey yet.
When they first sign, the page creates their passkey (`agatha_node.passkeys`,
a first passkey): its `key.registered` is drafted for the admin who invited
them, who signs it with one Touch ID. A passkey never signs its own
registration.

Sign-in is by passkey only (decision a1be013a): a member on a device with no
passkey for this address gets a sign-in link from an admin, one use and 15
minutes, which opens an account session. The sign-in page asks for no address.
Neither link grants any authority: a person event still takes a passkey
assertion over that event (invariant 4).

    POST /api/t/{team}/email-invitations  {person, name?, role?, email?}: drafts the
                                          person and the role when needed, records
                                          the invitation, answers with its link and
                                          mails it to `email` when given
    GET  /api/t/{team}/email-invitations  the team's invitations (admins), and
                                          whether an email provider is configured
    POST /api/t/{team}/email-invitations/{person}/link
                                          "New link": revokes the person's open
                                          invitation and issues a fresh code
    POST /api/web/join                    {code}: an invitation link -> an account
                                          session of the invited person, once their
                                          person and role are signed
    POST /api/t/{team}/sign-in-links      {person}: a sign-in link for a member's
                                          new device (admins)
    POST /api/login/email                 gone (410): no sign-in link by email
    POST /api/login/email/redeem          {code}: a sign-in link -> an account session
    GET  /api/t/{team}/passkey            the acting person's passkey: none, waiting
                                          (for whom) or active

The invitation records and links live in the node-wide database, beside the
account sessions (`AccountSessions.database`), as the SHA-256 of their codes, so
every admin of the server sees the invitations and a restart loses none. A code
is shown once, when it is issued: an older invitation gets a new link instead. No
event reaches the log from here but the drafts the admin signs.

Mail goes through a `Mailer`. No provider is configured in this repository yet
(C4 rule: the provider, its account and its secret are Luis's to create);
until then `OutboxMailer` writes each message, readable by the node's owner
only, to `outbox/` beside config.toml, and Settings offers no email field.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import asdict, astuple, dataclass
from typing import Any, Protocol

from agatha_core.members import person_actions, presence_keys, team_actions
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field

from agatha_node import drafts, inbox, members
from agatha_node.access import AccountSessions, Login
from agatha_node.config import Config, Home, write_private
from agatha_node.login import set_cookie
from agatha_node.team import TeamNode, fresh_state, log_header
from agatha_node.team import team_doc as shared_team_doc

INVITATION_TTL_MS = 7 * 24 * 60 * 60 * 1000
LINK_TTL_MS = 15 * 60 * 1000
MAX_EMAIL = 254  # characters (RFC 5321, a path of 256 with its brackets)
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
JOIN_PAGE = "/join"


def normalized(email: str) -> str | None:
    """The address as stored and compared (trimmed, lowercase), or None when it is not one."""
    found = email.strip().lower()
    return found if len(found) <= MAX_EMAIL and EMAIL.fullmatch(found) else None


def _digest(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


# -- mail ---------------------------------------------------------------------


@dataclass(frozen=True)
class Message:
    to: str
    subject: str
    text: str


class Mailer(Protocol):
    def send(self, message: Message) -> None: ...


class OutboxMailer:
    """Writes each message to `outbox/<n>.json`, mode 0600: the mailer of a node with no
    email provider configured."""

    def __init__(self, home: Home) -> None:
        self.folder = home.root / "outbox"

    def send(self, message: Message) -> None:
        name = f"{secrets.token_hex(8)}.json"
        write_private(self.folder / name, json.dumps(asdict(message), sort_keys=True))


def invitation_message(to: str, inviter: str, project: str, url: str) -> Message:
    return Message(
        to,
        f"{inviter} invited you to {project} on Agatha",
        f"{inviter} invited you to {project} on Agatha.\n\n"
        f"Open this link to join (it works once, for 7 days):\n{url}\n\n"
        "You can read your inbox at once. Agatha asks you to create a passkey the "
        "first time you sign something, and an admin approves it.\n\n"
        "If you did not expect this invitation, ignore this message.\n",
    )


# -- records ------------------------------------------------------------------


@dataclass(frozen=True)
class EmailInvitation:
    id: str
    team: str
    person: str
    email: str  # "" when the admin copies the link instead
    invited_by: str
    issued_ms: int
    expires_ms: int
    used_ms: int | None

    def state(self, now_ms: int) -> str:
        if self.used_ms is not None:
            return "used"
        return "expired" if self.expires_ms <= now_ms else "sent"

    def shown(self, now_ms: int) -> dict[str, Any]:
        return {**asdict(self), "state": self.state(now_ms)}


_COLUMNS = "id, team, person, email, invited_by, issued_ms, expires_ms, used_ms"


def _record(row: tuple[Any, ...]) -> EmailInvitation:
    found, team, person, email, by, issued, expires, used = row
    return EmailInvitation(
        str(found),
        str(team),
        str(person),
        str(email),
        str(by),
        int(issued),
        int(expires),
        None if used is None else int(used),
    )


class EmailLinks:
    """Invitations and sign-in links, kept as digests in the node-wide database."""

    def __init__(self, sessions: AccountSessions) -> None:
        self._sessions = sessions

    def now_ms(self) -> int:
        return self._sessions.now_ms()

    def invite(
        self, team: str, person: str, email: str, invited_by: str
    ) -> tuple[str, EmailInvitation]:
        """A fresh invitation code for `person` at `email`, and its record."""
        code = secrets.token_urlsafe(32)
        now = self.now_ms()
        found = EmailInvitation(
            "ei_" + secrets.token_hex(8),
            team,
            person,
            email,
            invited_by,
            now,
            now + INVITATION_TTL_MS,
            None,
        )
        with self._sessions.database() as db:
            db.execute(
                f"INSERT INTO email_invitations ({_COLUMNS}, digest) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*astuple(found), _digest(code)),
            )
        return code, found

    def of_team(self, team: str) -> list[EmailInvitation]:
        """The team's invitations, the latest first."""
        with self._sessions.database() as db:
            rows = db.query(
                f"SELECT {_COLUMNS} FROM email_invitations WHERE team = ? "
                "ORDER BY issued_ms DESC, id",
                (team,),
            )
        return [_record(tuple(r)) for r in rows]

    def latest(self, team: str, person: str) -> EmailInvitation | None:
        return next((x for x in self.of_team(team) if x.person == person), None)

    def invitation(self, code: str) -> EmailInvitation | None:
        """The invitation of a code that is neither used nor expired (not used up)."""
        if not code or len(code) > 256:
            return None
        with self._sessions.database() as db:
            rows = db.query(
                f"SELECT {_COLUMNS} FROM email_invitations WHERE digest = ?", (_digest(code),)
            )
        found = _record(tuple(rows[0])) if rows else None
        return found if found is not None and found.state(self.now_ms()) == "sent" else None

    def use(self, found: EmailInvitation) -> bool:
        """Mark the invitation used; False when another request used it first."""
        with self._sessions.database() as db:
            unused = db.query(
                "SELECT id FROM email_invitations WHERE id = ? AND used_ms IS NULL", (found.id,)
            )
            if not unused:
                return False
            db.execute(
                "UPDATE email_invitations SET used_ms = ? WHERE id = ?", (self.now_ms(), found.id)
            )
        return True

    def revoke(self, team: str, person: str) -> None:
        """End the open invitations of `person` in `team`: they read as expired."""
        now = self.now_ms()
        with self._sessions.database() as db:
            db.execute(
                "UPDATE email_invitations SET expires_ms = ? "
                "WHERE team = ? AND person = ? AND used_ms IS NULL AND expires_ms > ?",
                (now, team, person, now),
            )

    def issue_link(self, team: str, person: str) -> tuple[str, int]:
        """A sign-in link for a member's new device: its code and when it expires.

        The table of 0161's email sign-in links keeps it; its `email` column holds
        the member, `[team, person]` as JSON, which no address matches."""
        code = secrets.token_urlsafe(32)
        now = self.now_ms()
        with self._sessions.database() as db:
            db.execute("DELETE FROM email_links WHERE expires_ms <= ?", (now,))
            db.execute(
                "INSERT INTO email_links (digest, email, expires_ms) VALUES (?, ?, ?)",
                (_digest(code), json.dumps([team, person]), now + LINK_TTL_MS),
            )
        return code, now + LINK_TTL_MS

    def redeem_link(self, code: str) -> tuple[str, str] | None:
        """The (team, person) of a sign-in link that has not expired, once. A link mailed
        before decision a1be013a names an address and opens nothing."""
        if not code or len(code) > 256:
            return None
        with self._sessions.database() as db:
            rows = db.query(
                "SELECT email, expires_ms FROM email_links WHERE digest = ?", (_digest(code),)
            )
            db.execute("DELETE FROM email_links WHERE digest = ?", (_digest(code),))
        if not rows or int(rows[0][1]) <= self.now_ms():
            return None
        try:
            team, person = json.loads(str(rows[0][0]))
        except (ValueError, TypeError):
            return None
        return str(team), str(person)


# -- routes -------------------------------------------------------------------


class InviteIn(BaseModel):
    person: str
    name: str | None = Field(default=None, max_length=200)
    role: str | None = None  # none: send again, the person's roles stay as they are
    email: str | None = Field(default=None, max_length=MAX_EMAIL + 64)  # none: copy the link


class CodeIn(BaseModel):
    code: str


class PersonIn(BaseModel):
    person: str


def holds_role(doc: dict[str, Any], person: str) -> bool:
    return any(doc["roles"].get(person, {}).values())


def first_passkey_approver(
    doc: dict[str, Any], team: str, person: str, links: EmailLinks
) -> str | None:
    """Who signs the registration of `person`'s first passkey, made on a hosted node by
    a person signed in by email: the admin who invited them while they may, else
    the first team admin who may (core's `person_actions`)."""
    found = links.latest(team, person)
    candidates = ([found.invited_by] if found is not None else []) + sorted(doc["persons"])
    return next(
        (c for c in candidates if c != person and person_actions(doc, person, c)),
        None,
    )


def waiting_registrations(home: Home, team: str, person: str | None = None) -> list[drafts.Draft]:
    """Unsigned `key.registered` drafts of presence keys in `team`, of `person`'s keys
    when given: a first passkey waiting for an admin."""
    return [
        d
        for d in drafts.team_drafts(home, team)
        if d.body["type"] == "key.registered"
        and d.body["data"].get("key_class") == "presence"
        and (person is None or d.body["data"].get("person") == person)
    ]


def add_routes(
    app: FastAPI,
    home: Home,
    config: Callable[[], Config],
    open_team: Callable[[str], AbstractContextManager[TeamNode]],
    logins: AccountSessions,
    links: EmailLinks,
    mailer: Mailer,
    acting: Callable[[Request, str], str | None],
    described: Callable[[drafts.Draft, dict[str, Any]], dict[str, Any]],
    emails: bool = False,
) -> None:
    """`emails`: an email provider is configured, so Settings offers to mail an
    invitation; without one, the admin copies its link."""

    def hosted_origin() -> str:
        origin = config().hosted
        if origin is None:
            raise HTTPException(404, "invitations by email and email sign-in need a hosted node")
        return origin

    def team_doc(team: str) -> dict[str, Any]:
        found = shared_team_doc(home, config(), team)
        if found is None:
            raise HTTPException(404, f"team {team} is not on this node")
        return found

    def signer_of(request: Request, team: str) -> str:
        person = acting(request, team)
        if person is None:
            raise HTTPException(401, "sign in first")
        return person

    def admin_of(request: Request, team: str, doc: dict[str, Any]) -> str:
        signer = signer_of(request, team)
        if not team_actions(doc, signer):
            raise HTTPException(403, f"{signer} is not an admin of the team")
        return signer

    def mail_invitation(doc: dict[str, Any], signer: str, email: str, url: str) -> None:
        project = str(log_header(doc)["name"])
        inviter = str(doc["persons"].get(signer, {}).get("name") or signer)
        mailer.send(invitation_message(email, inviter, project, url))

    def open_session(request: Request, response: Response, *found: Login) -> None:
        token = logins.mint(*found, device=request.headers.get("user-agent", ""))
        set_cookie(response, token, logins.ttl_s, hosted_origin())

    @app.post("/api/t/{team}/email-invitations", status_code=201)
    def invite(team: str, body: InviteIn, request: Request) -> dict[str, Any]:
        """Invite a person: the person and role drafts the admin signs next (none that
        is signed or waiting already), and the link to copy, mailed at once when an
        address is given. It opens once both are signed."""
        origin = hosted_origin()
        signer = signer_of(request, team)
        email = "" if not (body.email or "").strip() else normalized(body.email or "")
        if email is None:
            raise HTTPException(422, f"{body.email!r} is not an email address")
        made: list[dict[str, Any]] = []
        with open_team(team) as node:
            doc = fresh_state(node).doc
            if not team_actions(doc, signer):
                raise HTTPException(403, f"{signer} is not an admin of the team")
            wanted: list[tuple[str, dict[str, Any]]] = []
            mine = drafts.person_drafts(home, team, signer)
            adding = any(
                d.body["type"] == "person.added" and d.body["data"]["person"] == body.person
                for d in mine
            )
            if body.person not in doc["persons"] and not adding:
                name = (body.name or "").strip()
                if not name:
                    raise HTTPException(422, "a new person needs a name")
                wanted.append(("person.added", {"person": body.person, "name": name}))
            grant = {"person": body.person, "role": body.role, "scope": "team"}
            granting = any(
                d.body["type"] == "role.granted" and d.body["data"] == grant for d in mine
            )
            held = doc["roles"].get(body.person, {}).get("team", [])
            if body.role is not None and body.role not in held and not granting:
                wanted.append(("role.granted", grant))
            for type_, data in wanted:
                try:
                    members.check_action(doc, signer, type_, data, mine)
                    draft = node.draft(type_, data, None, signer)
                except inbox.ActionRefused as exc:
                    raise HTTPException(exc.status, str(exc)) from exc
                except drafts.DraftError as exc:
                    raise HTTPException(422, str(exc)) from exc
                mine.append(draft)
                made.append(described(draft, {team: doc}))
        links.revoke(team, body.person)  # one open link per person
        code, found = links.invite(team, body.person, email, signer)
        url = f"{origin}{JOIN_PAGE}#i={code}"
        if email:
            mail_invitation(doc, signer, email, url)
        return {"invitation": found.shown(found.issued_ms), "drafts": made, "url": url}

    @app.get("/api/t/{team}/email-invitations")
    def invitations(team: str, request: Request) -> dict[str, Any]:
        hosted_origin()
        admin_of(request, team, team_doc(team))
        now = links.now_ms()
        latest: dict[str, dict[str, Any]] = {}
        for found in links.of_team(team):
            latest.setdefault(found.person, found.shown(now))
        return {"invitations": [latest[p] for p in sorted(latest)], "email": emails}

    @app.post("/api/t/{team}/email-invitations/{person}/link", status_code=201)
    def new_link(team: str, person: str, request: Request) -> dict[str, Any]:
        """ "New link": codes are kept as digests, so an invitation's link is shown only
        when it is issued. This revokes the person's open invitation and issues a
        fresh code to the same address, mailed when a provider is configured."""
        origin = hosted_origin()
        doc = team_doc(team)
        signer = admin_of(request, team, doc)
        latest = links.latest(team, person)
        if latest is None:
            raise HTTPException(404, f"{person} has no invitation in {team}")
        if latest.used_ms is not None:
            raise HTTPException(
                409, f"{person} joined already: copy a sign-in link for a new device instead"
            )
        links.revoke(team, person)
        code, found = links.invite(team, person, latest.email, signer)
        url = f"{origin}{JOIN_PAGE}#i={code}"
        if latest.email and emails:
            mail_invitation(doc, signer, latest.email, url)
        return {"invitation": found.shown(found.issued_ms), "url": url}

    @app.post("/api/web/join")
    def join(body: CodeIn, request: Request, response: Response) -> dict[str, Any]:
        """An invitation link opens an account session of the invited person, once.
        While the admin has not signed their person and role, the link is left
        unused and says so."""
        hosted_origin()
        found = links.invitation(body.code)
        if found is None or found.team not in config().teams:
            raise HTTPException(
                401, "this invitation was used already or has expired: ask for a new one"
            )
        doc = team_doc(found.team)
        if found.person not in doc["persons"] or not holds_role(doc, found.person):
            raise HTTPException(
                409,
                f"{found.invited_by} has not signed your invitation yet: open the link again"
                " once they have",
            )
        if not links.use(found):
            raise HTTPException(401, "this invitation was used already: ask for a new one")
        open_session(request, response, Login(found.team, found.person, ""))
        return {
            "team": found.team,
            "name": log_header(doc)["name"],
            "person": found.person,
            "invited_by": found.invited_by,
        }

    @app.post("/api/t/{team}/sign-in-links", status_code=201)
    def sign_in_link(team: str, body: PersonIn, request: Request) -> dict[str, Any]:
        """A sign-in link for a member on a new device (decision a1be013a): one use, 15
        minutes, an account session in `team`. The admin copies it and sends it."""
        origin = hosted_origin()
        doc = team_doc(team)
        admin_of(request, team, doc)
        if body.person not in doc["persons"] or not holds_role(doc, body.person):
            raise HTTPException(404, f"{body.person} is not a member of {team} with a role")
        code, expires = links.issue_link(team, body.person)
        return {
            "person": body.person,
            "url": f"{origin}{JOIN_PAGE}#e={code}",
            "expires_ms": expires,
        }

    @app.post("/api/login/email")
    def email_link() -> dict[str, Any]:
        """Gone with decision a1be013a: the sign-in page asks for no address."""
        hosted_origin()
        raise HTTPException(
            410,
            "sign-in links are no longer sent by email: ask an admin of your project for a"
            " sign-in link for this device",
        )

    @app.post("/api/login/email/redeem")
    def email_sign_in(body: CodeIn, request: Request, response: Response) -> dict[str, Any]:
        hosted_origin()
        member = links.redeem_link(body.code)
        if member is None or member[0] not in config().teams:
            member = None
        elif not holds_role(team_doc(member[0]), member[1]):
            member = None
        if member is None:
            raise HTTPException(
                401, "this sign-in link was used already or has expired: ask for a new one"
            )
        open_session(request, response, Login(member[0], member[1], ""))
        return {"logins": [{"team": member[0], "person": member[1]}]}

    @app.get("/api/t/{team}/passkey")
    def passkey(team: str, request: Request) -> dict[str, Any]:
        """Whether the acting person can sign in `team`: `active` (a registered passkey),
        `waiting` (a first passkey whose registration an admin has not signed yet,
        and who) or `none` (the page offers to create one)."""
        person = signer_of(request, team)
        doc = team_doc(team)
        if presence_keys(doc, person):
            return {"person": person, "state": "active"}
        waiting = waiting_registrations(home, team, person)
        if waiting:
            draft = waiting[0]
            return {
                "person": person,
                "state": "waiting",
                "approver": draft.person,
                "draft": draft.short,
            }
        approver = first_passkey_approver(doc, team, person, links)
        return {"person": person, "state": "none", "approver": approver}
