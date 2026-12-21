"""The server's settings, from environment variables only (server/README.md).

Secrets are never values here: the deploy key, the GitHub token and the
database password are files (container secrets) that variables name. The one
exception is opt-in: AGATHA_DATABASE_URL_FROM_ENV=1 lets AGATHA_DATABASE_URL
carry the password a platform binds to it (render.yaml).
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from agatha_node.config import ConfigError, check_hosted_origin
from agatha_node.github import split_slug

DEFAULT_DATA = "/data"
DEFAULT_PORT = 7340
DEFAULT_RUNTIME = "/run/agatha"
SYNC_INTERVAL_S = 60.0
INGEST_INTERVAL_S = 300.0

_SECRET_NAMES = re.compile(r"TOKEN|PASSWORD|SECRET|PRIVATE")
# The one exception (proposed decision 121eb700): on a platform that binds the
# database's connection string to an env var (render.yaml, fromDatabase), the
# deployment opts in and AGATHA_DATABASE_URL may carry the password. Nothing else.
DATABASE_URL_FROM_ENV = "AGATHA_DATABASE_URL_FROM_ENV"


@dataclass(frozen=True)
class Settings:
    origin: str  # AGATHA_ORIGIN: https://app.<domain>, the hosted origin
    data: Path  # AGATHA_DATA: the persistent volume
    home: Path  # AGATHA_HOME: the node home, by default <data>/home
    runtime: Path  # AGATHA_RUNTIME_DIR: secrets copied with private modes (a tmpfs)
    listen: str = "0.0.0.0"  # AGATHA_LISTEN: inside the container; Caddy is in front
    port: int = DEFAULT_PORT  # AGATHA_PORT
    node: str | None = None  # AGATHA_NODE: the node name on first start
    log_remote: str | None = None  # AGATHA_LOG_REMOTE: the team log's git URL
    # AGATHA_LOG_REMOTES: more logs of the organization (its organization log and
    # other project logs), joined like the first one; AGATHA_REPOS link to the first.
    log_remotes: tuple[str, ...] = field(default_factory=tuple)
    person: str | None = None  # AGATHA_PERSON: the service person the node acts for
    repos: tuple[str, ...] = field(default_factory=tuple)  # AGATHA_REPOS: host/owner/name
    deploy_key_file: Path | None = None  # AGATHA_GIT_SSH_KEY_FILE: the log's deploy key
    # AGATHA_GIT_SSH_KEY_FILES: one deploy key per entry of AGATHA_LOG_REMOTES, in
    # its order (GitHub refuses a deploy key on a second repository, decision 0148).
    deploy_key_files: tuple[Path, ...] = field(default_factory=tuple)
    known_hosts_file: Path | None = None  # AGATHA_GIT_KNOWN_HOSTS: pinned host keys
    clickup_token_file: Path | None = None  # AGATHA_CLICKUP_TOKEN_FILE: the ClickUp token
    shortcut_token_file: Path | None = None  # AGATHA_SHORTCUT_TOKEN_FILE: the Shortcut token
    web_dir: Path | None = None  # AGATHA_WEB_DIR: the built web app
    sync_interval: float = SYNC_INTERVAL_S  # AGATHA_SYNC_INTERVAL
    ingest_interval: float = INGEST_INTERVAL_S  # AGATHA_INGEST_INTERVAL; 0 turns it off
    passkey_only: bool = False  # AGATHA_PASSKEY_ONLY=1: no password sign-in

    @property
    def repos_dir(self) -> Path:
        return self.data / "repos"

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if environ is None else environ

        def get(name: str) -> str | None:
            value = env.get(name, "").strip()
            return value or None

        origin = get("AGATHA_ORIGIN")
        if origin is None:
            raise ConfigError("AGATHA_ORIGIN is required: the https origin people sign in at")
        check_hosted_origin(origin)
        data = Path(get("AGATHA_DATA") or DEFAULT_DATA)
        log_remote, person = get("AGATHA_LOG_REMOTE"), get("AGATHA_PERSON")
        if (log_remote is None) != (person is None):
            raise ConfigError("set AGATHA_LOG_REMOTE and AGATHA_PERSON together")
        repos = tuple(r for r in re.split(r"[\s,]+", get("AGATHA_REPOS") or "") if r)
        for repo in repos:
            try:
                host, _, _ = split_slug(repo)
            except ValueError as exc:
                raise ConfigError(f"AGATHA_REPOS: {exc}") from exc
            if host != "github.com":
                raise ConfigError(f"AGATHA_REPOS: only github.com repositories: {repo}")
        log_remotes = tuple(r for r in re.split(r"[\s,]+", get("AGATHA_LOG_REMOTES") or "") if r)
        if log_remotes and log_remote is None:
            raise ConfigError("AGATHA_LOG_REMOTES needs AGATHA_LOG_REMOTE and AGATHA_PERSON")
        key_files = tuple(
            Path(f) for f in re.split(r"[\s,]+", get("AGATHA_GIT_SSH_KEY_FILES") or "") if f
        )
        if key_files and len(key_files) != len(log_remotes):
            raise ConfigError(
                f"AGATHA_GIT_SSH_KEY_FILES names {len(key_files)} files for "
                f"{len(log_remotes)} AGATHA_LOG_REMOTES: one key file per log, in order"
            )
        if not all(f.is_absolute() for f in key_files):
            raise ConfigError("AGATHA_GIT_SSH_KEY_FILES holds absolute paths of key files")
        if repos and log_remote is None:
            raise ConfigError("AGATHA_REPOS needs AGATHA_LOG_REMOTE: repos belong to its team")
        return cls(
            origin=origin,
            data=data,
            home=Path(get("AGATHA_HOME") or data / "home"),
            runtime=Path(get("AGATHA_RUNTIME_DIR") or DEFAULT_RUNTIME),
            listen=get("AGATHA_LISTEN") or "0.0.0.0",
            port=_number(get("AGATHA_PORT"), DEFAULT_PORT, "AGATHA_PORT", int),
            node=get("AGATHA_NODE"),
            log_remote=log_remote,
            log_remotes=log_remotes,
            person=person,
            repos=repos,
            deploy_key_file=_path(get("AGATHA_GIT_SSH_KEY_FILE")),
            deploy_key_files=key_files,
            known_hosts_file=_path(get("AGATHA_GIT_KNOWN_HOSTS")),
            clickup_token_file=_path(get("AGATHA_CLICKUP_TOKEN_FILE")),
            shortcut_token_file=_path(get("AGATHA_SHORTCUT_TOKEN_FILE")),
            web_dir=_path(get("AGATHA_WEB_DIR")),
            sync_interval=_number(
                get("AGATHA_SYNC_INTERVAL"), SYNC_INTERVAL_S, "AGATHA_SYNC_INTERVAL", float
            ),
            ingest_interval=_number(
                get("AGATHA_INGEST_INTERVAL"), INGEST_INTERVAL_S, "AGATHA_INGEST_INTERVAL", float
            ),
            passkey_only=get("AGATHA_PASSKEY_ONLY") == "1",
        )


def secret_values_in(environ: Mapping[str, str]) -> list[str]:
    """Names of variables that look like they hold a secret value, not a file.

    The server refuses them: a value in the environment ends up in `docker
    inspect`, in crash reports and in images built with it.
    """
    found = {
        name
        for name, value in environ.items()
        if value
        and (name.startswith("AGATHA_") or name in ("GITHUB_TOKEN", "PGPASSWORD"))
        and _SECRET_NAMES.search(name)
        and not name.endswith("_FILE")
    }
    url = environ.get("AGATHA_DATABASE_URL", "")
    has_password = ("://" in url and urlsplit(url).password) or "password=" in url
    if has_password and environ.get(DATABASE_URL_FROM_ENV) != "1":
        found.add("AGATHA_DATABASE_URL (a password in the URL)")
    return sorted(found)


def _path(value: str | None) -> Path | None:
    return Path(value) if value else None


def _number[N: (int, float)](value: str | None, default: N, name: str, kind: type[N]) -> N:
    if value is None:
        return default
    try:
        number = kind(value)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number: {value!r}") from exc
    if number < 0:
        raise ConfigError(f"{name} must not be negative: {value!r}")
    return number
