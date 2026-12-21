"""Key requests: a person's first passkey, created on their own node and registered
by an admin on another (decision 0129).

`agatha key request --presence` opens the person's own node, which creates the
passkey and keeps its credential id (decision 0036). The node prints a request
token: the team, the person, the key id and the public key, which are the data
of the `key.registered` an admin drafts with
`agatha key register --presence --person P --request TOKEN`. Both nodes print
the same fingerprint of those four fields. Comparing it out loud proves that
the token is the one the person's node printed. The token carries nothing
secret, and nothing in it proves who sent it.

    token        agatha-key-request.v1.<base64url of the canonical JSON of the fields>
    fingerprint  5 groups of 4 hex digits: the first 80 bits of
                 SHA-256("agatha-node:key-request:" + canonical JSON of the fields)
    phrase       8 words of the same digest, its first 88 bits (`agatha_node.phrase`):
                 what people compare; the hex stays as a technical detail

The token and the fingerprint are the node's, never in the log: the event is
an ordinary `key.registered`, which core checks as any other.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from agatha_core.canonical import canonical_bytes, parse_json
from agatha_core.crypto import p256_public_key
from agatha_core.encoding import b64url_decode, b64url_encode

from agatha_node import phrase
from agatha_node.config import Config, Home

PREFIX = "agatha-key-request.v1."
FIELDS = ("team", "person", "key", "public_key")
FINGERPRINT_DOMAIN = b"agatha-node:key-request:"
FINGERPRINT_HEX = 20


class RequestError(ValueError):
    """A request token the node does not accept; the message says why."""


def _digest(team: str, person: str, key: str, public_key: str) -> bytes:
    fields = {"team": team, "person": person, "key": key, "public_key": public_key}
    return hashlib.sha256(FINGERPRINT_DOMAIN + canonical_bytes(fields)).digest()


def fingerprint(team: str, person: str, key: str, public_key: str) -> str:
    """The fingerprint both nodes print, over the fields `key.registered` carries."""
    head = _digest(team, person, key, public_key).hex()[:FINGERPRINT_HEX]
    return " ".join(head[i : i + 4] for i in range(0, FINGERPRINT_HEX, 4))


def fingerprint_phrase(team: str, person: str, key: str, public_key: str) -> str:
    """The fingerprint as the words people compare (`agatha_node.phrase`)."""
    return phrase.words(_digest(team, person, key, public_key), phrase.FINGERPRINT_WORDS)


@dataclass(frozen=True)
class KeyRequest:
    team: str
    person: str
    key: str
    public_key: str  # base64url of the 65-byte uncompressed P-256 point

    @property
    def token(self) -> str:
        fields = {name: getattr(self, name) for name in FIELDS}
        return PREFIX + b64url_encode(canonical_bytes(fields))

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.team, self.person, self.key, self.public_key)

    @property
    def phrase(self) -> str:
        return fingerprint_phrase(self.team, self.person, self.key, self.public_key)

    def data(self) -> dict[str, str]:
        """The `data` of the `key.registered` an admin signs."""
        return {
            "key": self.key,
            "key_class": "presence",
            "person": self.person,
            "public_key": self.public_key,
        }

    def to_doc(self) -> dict[str, str]:
        return {
            "team": self.team,
            "person": self.person,
            "key": self.key,
            "token": self.token,
            "fingerprint": self.fingerprint,
            "phrase": self.phrase,
        }


def key_pattern(person: str) -> re.Pattern[str]:
    """Key ids of `person`'s passkeys (`agatha_node.webauthn.key_id_for_credential`)."""
    return re.compile(rf"k_{re.escape(person.removeprefix('p_'))}_[0-9a-f]{{8}}")


def parse(token: str) -> KeyRequest:
    """The request in a token, checked; RequestError says what is wrong.

    Whitespace is ignored, so a token wrapped by a chat window still reads.
    """
    from agatha_node.members import PERSON_ID  # members imports drafts, which imports this

    text = "".join(token.split())
    if not text.startswith(PREFIX):
        raise RequestError(
            "not a key request token: it starts with "
            f"{PREFIX!r} (printed by `agatha key request --presence`)"
        )
    try:
        doc = parse_json(b64url_decode(text.removeprefix(PREFIX)))
    except ValueError as exc:  # FormatError is one
        raise RequestError("the token is damaged: copy it again, whole") from exc
    if not isinstance(doc, Mapping) or sorted(doc) != sorted(FIELDS):
        raise RequestError(f"the token must hold exactly {', '.join(FIELDS)}")
    if not all(isinstance(doc[name], str) and doc[name] for name in FIELDS):
        raise RequestError("every field of the token must be a non-empty string")
    request = KeyRequest(**{name: str(doc[name]) for name in FIELDS})
    if PERSON_ID.fullmatch(request.person) is None:
        raise RequestError(f"a person id has the form p_<name>, not {request.person!r}")
    if key_pattern(request.person).fullmatch(request.key) is None:
        raise RequestError(f"{request.key!r} is not a passkey id of {request.person}")
    try:
        p256_public_key(b64url_decode(request.public_key))
    except ValueError as exc:
        raise RequestError("the public key is not an uncompressed P-256 point") from exc
    return request


def waiting(
    config: Config, doc: Mapping[str, Any], team: str, person: str | None = None
) -> list[KeyRequest]:
    """Requests of `person` (by default this node's person) in `team`: their passkeys
    in the credential map whose key is not in the log yet, by key id."""
    person = person or config.teams[team].person
    keys = doc.get("keys", {})
    found = {
        c.key: KeyRequest(team, person, c.key, c.public_key)
        for c in config.credentials.values()
        if c.person == person and c.key not in keys
    }
    return [found[key] for key in sorted(found)]


def check_registration(
    home: Home, doc: Mapping[str, Any], team: str, request: KeyRequest, signer: str
) -> bool:
    """Whether `signer` may draft the registration of `request` in `team`: False when
    that passkey is registered already; RequestError says why not. The person must be
    a member, or added by a draft of `signer`, who then drafts as an admin."""
    from agatha_core.members import person_actions, team_actions

    from agatha_node import drafts  # drafts imports this module

    if request.team != team:
        raise RequestError(f"the request is for team {request.team}, not {team}")
    registered = doc["keys"].get(request.key)
    if registered is not None:
        if registered["person"] == request.person and registered["key_class"] == "presence":
            return False
        raise RequestError(f"key id {request.key} is taken in team {team}")
    if request.person in doc["persons"]:
        allowed = bool(person_actions(doc, request.person, signer))
    elif any(
        d.body["type"] == "person.added" and d.body["data"]["person"] == request.person
        for d in drafts.team_drafts(home, team)
        if d.person == signer
    ):
        allowed = bool(team_actions(doc, signer))  # an admin adds them first
    else:
        raise RequestError(
            f"{request.person} is not a member of team {team}: "
            "add them first (Settings, Add person)"
        )
    if not allowed:
        raise RequestError(
            f"{signer} cannot register a passkey of {request.person}: "
            "it takes an admin of the team with a passkey"
        )
    return True
