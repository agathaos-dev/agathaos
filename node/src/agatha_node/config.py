"""Node home, config and node key (docs/specs/02-node.md, "Local layout").

The home is `$AGATHA_HOME`, by default `~/.agatha`:

    config.toml            node id, key id, API token, teams (by organization under
                           `[orgs.<org>.teams]`), passkey credentials and, on a
                           server, the hosted origin (0600)
    keys/<node>.ed25519    node key: base64url of the raw ed25519 private key (0600)
    keys/<node>.x25519     encryption key: base64url of the raw X25519 private key (0600)
    keys/<org>/<node>.*    the node and encryption keys of one organization's projects
                           (spec 08, "Node identity across organizations")
    teams/<team>/log/      clone of the team log repository
    teams/<team>/content/  separable content: blobs and wrap records (the `content` branch)
    teams/<team>/agatha.db SQLite store and projection (in Postgres instead when
                           AGATHA_DATABASE_URL is set, docs/decisions/0140)
    teams/<team>/drafts/   person drafts waiting for a passkey signature
    pending/<team>.json    team creations waiting for the founder's passkey
    secrets/shortcut-<team>.token  the team's Shortcut API token (0600, decision 0123)
    secrets/shortcut.token         every team's Shortcut token, when a team has none of
                                   its own (a hosted server's AGATHA_SHORTCUT_TOKEN_FILE)
    secrets/clickup-<team>.token   the team's ClickUp API token (0600, decision 0188)
    secrets/clickup.token          every team's ClickUp token, when a team has none of
                                   its own (a hosted server's AGATHA_CLICKUP_TOKEN_FILE)
    web-codes/             one-use codes of the web flow (SHA-256 only)

A node key never signs person events (CLAUDE.md, invariant 4): it only signs
agent and system events, through `agatha_node.emit`. The encryption key never
signs; it opens the scope keys wrapped for this node (spec section 3).
"""

from __future__ import annotations

import os
import re
import secrets
import stat
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agatha_core.catalog import CATALOG
from agatha_core.encoding import b64url_decode, b64url_encode
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from agatha_node import tomlw

NODE_PATTERN = re.compile(r"n_[a-z0-9][a-z0-9_-]{0,60}")
DEFAULT_PORT = 7340
HOSTED_ORIGIN = re.compile(
    r"https://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]{1,5})?|http://localhost(:[0-9]{1,5})?"
)


class ConfigError(Exception):
    """The home or a config file is missing, malformed or unsafe."""


def default_home(environ: Mapping[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    value = env.get("AGATHA_HOME")
    return Path(value) if value else Path.home() / ".agatha"


def check_node_name(node: str) -> None:
    if NODE_PATTERN.fullmatch(node) is None:
        raise ConfigError(f"node name must match {NODE_PATTERN.pattern}")


def key_id_for(node: str) -> str:
    """Key id of a node's key: `k_` + the node name without its `n_` prefix."""
    return "k_" + node.removeprefix("n_")


def encryption_key_id_for(node: str) -> str:
    """Key id of a node's encryption key: its node key id + `_x25519`."""
    return key_id_for(node) + "_x25519"


def check_organization(org: str) -> None:
    if not CATALOG.is_organization_id(org):
        raise ConfigError(f"organization {org!r} must be org_ followed by a lowercase slug")


@dataclass
class TeamConfig:
    log_remote: str
    person: str
    repos: list[str] = field(default_factory=list)
    # Shortcut epic id -> initiative id, set by a person (`agatha shortcut map`).
    shortcut_epics: dict[str, str] = field(default_factory=dict)
    # The organization of this project: its keys are that organization's (spec 08).
    # None for a team that belongs to none, which uses the node's own keys.
    organization: str | None = None
    # The server whose relay this node posts to and subscribes to (agatha_node.relay).
    relay: str | None = None
    # The hosted origin whose account keeps this node's person's drafts (agatha_node.account).
    account: str | None = None

    def to_doc(self) -> dict[str, Any]:
        doc: dict[str, Any] = {
            "log_remote": self.log_remote,
            "person": self.person,
            "repos": list(self.repos),
        }
        if self.shortcut_epics:
            doc["shortcut_epics"] = dict(sorted(self.shortcut_epics.items(), key=_epic_order))
        if self.relay is not None:
            doc["relay"] = self.relay
        if self.account is not None:
            doc["account"] = self.account
        return doc


def _epic_order(item: tuple[str, str]) -> int:
    return int(item[0])


@dataclass
class Credential:
    """A passkey registered through this node: its WebAuthn credential id maps to a key id.

    Local to the node, never in the log (docs/decisions/0036): the browser needs
    the credential id to ask for an assertion, the event only names the key.
    """

    key: str
    person: str
    public_key: str
    # Shown in Settings: a name given at registration and the RP ID it was made
    # for, known only to the node that ran the ceremony (decision 814b489f).
    name: str | None = None
    rp_id: str | None = None

    def to_doc(self) -> dict[str, str]:
        doc = {"key": self.key, "person": self.person, "public_key": self.public_key}
        if self.name is not None:
            doc["name"] = self.name
        if self.rp_id is not None:
            doc["rp_id"] = self.rp_id
        return doc


def check_hosted_origin(origin: str) -> None:
    """A hosted origin is `https://<host>[:port]`, or `http://localhost[:port]` for tests."""
    if HOSTED_ORIGIN.fullmatch(origin) is None:
        raise ConfigError(
            "the hosted origin must be https://<host>[:port] (or http://localhost:<port>), "
            f"with no path: {origin!r}"
        )


@dataclass
class Config:
    node: str
    key: str
    api_token: str
    teams: dict[str, TeamConfig] = field(default_factory=dict)
    credentials: dict[str, Credential] = field(default_factory=dict)
    # Hosted mode (docs/decisions/0139): the origin people sign in at, e.g.
    # https://app.example.com. One node then serves every person of its teams.
    hosted: str | None = None

    def to_doc(self) -> dict[str, Any]:
        orgs: dict[str, Any] = {}
        for name, t in sorted(self.teams.items()):
            if t.organization is not None:
                orgs.setdefault(t.organization, {"teams": {}})["teams"][name] = t.to_doc()
        doc: dict[str, Any] = {
            "node": self.node,
            "key": self.key,
            "api_token": self.api_token,
            "teams": {
                name: t.to_doc() for name, t in sorted(self.teams.items()) if t.organization is None
            },
            "credentials": {cid: c.to_doc() for cid, c in sorted(self.credentials.items())},
        }
        if orgs:
            doc["orgs"] = dict(sorted(orgs.items()))
        if self.hosted is not None:
            doc["hosted"] = {"origin": self.hosted}
        return doc

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> Config:
        try:
            teams = {name: _team(t, None) for name, t in doc.get("teams", {}).items()}
            for org, org_doc in doc.get("orgs", {}).items():
                check_organization(org)
                for name, t in org_doc.get("teams", {}).items():
                    if name in teams:
                        raise ConfigError(f"team {name} is in the config twice")
                    teams[name] = _team(t, org)
            credentials = {
                cid: Credential(
                    key=_text(c, "key"),
                    person=_text(c, "person"),
                    public_key=_text(c, "public_key"),
                    name=_text(c, "name") if "name" in c else None,
                    rp_id=_text(c, "rp_id") if "rp_id" in c else None,
                )
                for cid, c in doc.get("credentials", {}).items()
            }
            hosted = _text(doc["hosted"], "origin") if "hosted" in doc else None
            if hosted is not None:
                check_hosted_origin(hosted)
            return cls(
                node=_text(doc, "node"),
                key=_text(doc, "key"),
                api_token=_text(doc, "api_token"),
                teams=teams,
                credentials=credentials,
                hosted=hosted,
            )
        except (AttributeError, TypeError) as exc:
            raise ConfigError(f"malformed config: {exc}") from exc

    def team(self, name: str | None) -> tuple[str, TeamConfig]:
        """The named team, or the only project when no name is given (`projects.resolve`
        picks the name from the command line, the environment or the repository). An
        organization log is never the only project: it is named, or `--org` picks it."""
        if name is None:
            projects = [t for t in self.teams if not CATALOG.is_organization_id(t)]
            if len(projects) != 1:
                known = ", ".join(sorted(projects)) or "none"
                raise ConfigError(
                    "cannot tell which project: pass --project, set AGATHA_PROJECT or run "
                    f"in a linked repository (projects on this node: {known})"
                )
            name = projects[0]
        if name not in self.teams:
            raise ConfigError(f"project {name} is not on this node; run `agatha team join`")
        return name, self.teams[name]

    def organizations(self) -> dict[str, list[str]]:
        """Each organization on this node and its projects, sorted."""
        orgs: dict[str, list[str]] = {}
        for name, t in sorted(self.teams.items()):
            if t.organization is not None:
                orgs.setdefault(t.organization, []).append(name)
        return dict(sorted(orgs.items()))


def _team(doc: Mapping[str, Any], organization: str | None) -> TeamConfig:
    return TeamConfig(
        log_remote=_text(doc, "log_remote"),
        person=_text(doc, "person"),
        repos=[str(r) for r in doc.get("repos", [])],
        shortcut_epics=_epics(doc.get("shortcut_epics", {})),
        organization=organization,
        relay=_text(doc, "relay") if "relay" in doc else None,
        account=_text(doc, "account") if "account" in doc else None,
    )


def _epics(doc: Mapping[str, Any]) -> dict[str, str]:
    epics = {str(epic): str(initiative) for epic, initiative in doc.items()}
    if not all(epic.isdigit() for epic in epics):
        raise ConfigError("shortcut_epics keys must be Shortcut epic ids")
    return epics


def _text(doc: Mapping[str, Any], name: str) -> str:
    value = doc.get(name)
    if not isinstance(value, str) or not value:
        raise ConfigError(f"config field {name} must be a non-empty string")
    return value


def write_private(path: Path, text: str) -> None:
    """Write a file atomically with mode 0600."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


class Home:
    """Paths and files of one node home."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else default_home()

    @property
    def config_path(self) -> Path:
        return self.root / "config.toml"

    def keys_dir(self, org: str | None = None) -> Path:
        """Where the keys of an organization's projects live; `keys/` for the rest."""
        if org is None:
            return self.root / "keys"
        check_organization(org)
        return self.root / "keys" / org

    def key_path(self, node: str, org: str | None = None) -> Path:
        return self.keys_dir(org) / f"{node}.ed25519"

    def encryption_key_path(self, node: str, org: str | None = None) -> Path:
        return self.keys_dir(org) / f"{node}.x25519"

    def team_dir(self, team: str) -> Path:
        return self.root / "teams" / team

    def content_dir(self, team: str) -> Path:
        return self.team_dir(team) / "content"

    def log_dir(self, team: str) -> Path:
        return self.team_dir(team) / "log"

    def db_path(self, team: str) -> Path:
        return self.team_dir(team) / "agatha.db"

    def drafts_dir(self, team: str) -> Path:
        return self.team_dir(team) / "drafts"

    def shortcut_token_path(self, team: str | None = None) -> Path:
        """A team's Shortcut token; with no team, the one every team falls back on."""
        name = "shortcut.token" if team is None else f"shortcut-{team}.token"
        return self.root / "secrets" / name

    def clickup_token_path(self, team: str | None = None) -> Path:
        """A team's ClickUp token; with no team, the one every team falls back on."""
        name = "clickup.token" if team is None else f"clickup-{team}.token"
        return self.root / "secrets" / name

    @staticmethod
    def check_private(path: Path) -> None:
        """ConfigError if a secret file is readable by others."""
        _check_private(path)

    @property
    def pending_dir(self) -> Path:
        return self.root / "pending"

    @property
    def drafts_key_path(self) -> Path:
        """A hosted node's key that seals each person's drafts at rest (agatha_node.drafts)."""
        return self.root / "keys" / "drafts.key"

    def ensure_drafts_key(self) -> None:
        """Create the drafts key once (32 random bytes, mode 0600)."""
        if not self.drafts_key_path.exists():
            _create_once(self.drafts_key_path, b64url_encode(secrets.token_bytes(32)))

    @property
    def codes_dir(self) -> Path:
        return self.root / "web-codes"

    @property
    def invitations_dir(self) -> Path:
        """What became of each invitation (sent, used, expired), never its code."""
        return self.root / "invitations"

    # -- config ----------------------------------------------------------------

    def exists(self) -> bool:
        return self.config_path.exists()

    def load(self) -> Config:
        if not self.exists():
            raise ConfigError(f"no node at {self.root}; run `agatha init`")
        _check_private(self.config_path)
        try:
            doc = tomllib.loads(self.config_path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{self.config_path}: {exc}") from exc
        return Config.from_doc(doc)

    def save(self, config: Config) -> None:
        write_private(self.config_path, tomlw.dumps(config.to_doc()))

    def init(self, node: str | None = None, private_key: str | None = None) -> Config:
        """Create the node key and config. Never overwrites an existing node.

        `private_key` (base64url of the raw ed25519 key, as in `keys/<node>.ed25519`)
        recreates a node whose key was made elsewhere, such as the CI node's
        kept as a secret; by default a new key is generated.
        """
        if self.exists():
            raise ConfigError(f"a node already exists at {self.root}")
        node = node or "n_" + secrets.token_hex(6)
        check_node_name(node)
        key_path = self.key_path(node)
        if key_path.exists():
            raise ConfigError(f"{key_path} exists; refusing to overwrite a key")
        if private_key is None:
            key = Ed25519PrivateKey.generate()
        else:
            try:
                key = Ed25519PrivateKey.from_private_bytes(b64url_decode(private_key.strip()))
            except ValueError as exc:
                raise ConfigError("the key is not a base64url ed25519 private key") from exc
        write_private(key_path, _raw_private(key) + "\n")
        config = Config(node=node, key=key_id_for(node), api_token=secrets.token_urlsafe(32))
        self.save(config)
        return config

    # -- node key --------------------------------------------------------------

    def private_key(self, config: Config, org: str | None = None) -> Ed25519PrivateKey:
        """The node key of `org`'s projects, or the node's own key when `org` is None."""
        path = self.key_path(config.node, org)
        if not path.exists():
            hint = f"; run `agatha team upgrade` or join a project of {org}" if org else ""
            raise ConfigError(f"node key {path} is missing{hint}")
        _check_private(path)
        try:
            raw = b64url_decode(path.read_text(encoding="ascii").strip())
            return Ed25519PrivateKey.from_private_bytes(raw)
        except ValueError as exc:
            raise ConfigError(f"node key {path} is malformed") from exc

    def ensure_node_key(self, config: Config, org: str) -> Ed25519PrivateKey:
        """The node key of `org`, created on first use: two organizations never see the
        same public key (spec 08). Never overwrites a key."""
        path = self.key_path(config.node, org)
        if not path.exists():
            _create_once(path, _raw_private(Ed25519PrivateKey.generate()))
        return self.private_key(config, org)

    def public_key(self, config: Config, org: str | None = None) -> str:
        """The node's public key (of `org`'s projects) as base64url of the raw 32 bytes."""
        raw = (
            self.private_key(config, org)
            .public_key()
            .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        )
        return b64url_encode(raw)

    # -- encryption key ----------------------------------------------------------

    def encryption_key(self, config: Config, org: str | None = None) -> X25519PrivateKey | None:
        """This node's X25519 key (of `org`'s projects), or None before
        `agatha key register --encryption`."""
        path = self.encryption_key_path(config.node, org)
        if not path.exists():
            return None
        _check_private(path)
        try:
            return X25519PrivateKey.from_private_bytes(
                b64url_decode(path.read_text(encoding="ascii").strip())
            )
        except ValueError as exc:
            raise ConfigError(f"encryption key {path} is malformed") from exc

    def ensure_encryption_key(self, config: Config, org: str | None = None) -> X25519PrivateKey:
        """This node's X25519 key (of `org`'s projects), created on first use. Never
        overwrites a key."""
        key = self.encryption_key(config, org)
        if key is not None:
            return key
        path = self.encryption_key_path(config.node, org)
        _create_once(path, b64url_encode(X25519PrivateKey.generate().private_bytes_raw()))
        created = self.encryption_key(config, org)
        assert created is not None
        return created


def _raw_private(key: Ed25519PrivateKey) -> str:
    raw = key.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    return b64url_encode(raw)


def _create_once(path: Path, text: str) -> None:
    """Write a private key file unless another process created it first."""
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    write_private(tmp, text + "\n")
    try:
        os.link(tmp, path)  # fails if another process created the key first
    except FileExistsError:
        pass
    finally:
        tmp.unlink(missing_ok=True)


def _check_private(path: Path) -> None:
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        raise ConfigError(f"{path} is readable by others (mode {mode:o}); run chmod 600")
