"""Bring the node home on the volume to what the settings say, idempotently.

- **Home.** Created on first start with a new node key, which never leaves the
  volume. Hosted mode is set to `AGATHA_ORIGIN`.
- **Deploy key.** Copied from its secret file to the runtime directory with
  mode 0600 (ssh refuses a key others can read), and `GIT_SSH_COMMAND` points
  git at it, so every git call of this process and of `agatha-server agatha ...`
  uses it. With `AGATHA_GIT_SSH_KEY_FILES` each log remote has its own key:
  git's ssh command is `agatha_server.ssh`, which picks the key by the
  repository git asks for (docs/decisions/0148).
- **ClickUp token.** Copied from `AGATHA_CLICKUP_TOKEN_FILE` to the home's
  `secrets/clickup.token` (0600), which every team's ClickUp connector reads
  (docs/decisions/0188); so is the Shortcut token, from
  `AGATHA_SHORTCUT_TOKEN_FILE` to `secrets/shortcut.token` (docs/decisions/0192).
- **Team.** Joined from `AGATHA_LOG_REMOTE` for `AGATHA_PERSON` when it is not
  in the config yet, and so is each log of `AGATHA_LOG_REMOTES` (the
  organization log and other project logs of an open server for one
  organization). A failure (the deploy key not added yet) is logged and retried
  every round.
- **Repositories.** Each of `AGATHA_REPOS` is cloned under `<data>/repos` over
  https with the GitHub token, pulled before each ingestion and linked to the
  team, so `agatha serve`'s ingestion reads it.
"""

from __future__ import annotations

import base64
import logging
import os
import shutil
import time
from collections.abc import Callable, MutableMapping
from pathlib import Path

from agatha_node.config import ConfigError, Home
from agatha_node.gitcmd import GitError, git
from agatha_node.github import split_slug, token_from_environment
from agatha_node.repos import RepoLink, read_link, write_link
from agatha_node.sync import SyncError
from agatha_node.team import join

from agatha_server import ssh
from agatha_server.settings import Settings

log = logging.getLogger("agatha.server")


def prepare_environment(
    settings: Settings, environ: MutableMapping[str, str] | None = None
) -> None:
    """The process environment git and the node read: home and deploy key."""
    env = os.environ if environ is None else environ
    env["AGATHA_HOME"] = str(settings.home)
    if settings.web_dir is not None:
        env["AGATHA_WEB_DIR"] = str(settings.web_dir)
    default = _private_copy(settings.deploy_key_file, settings.runtime / "deploy_key", settings)
    if not settings.deploy_key_files and default is None:
        return  # none, or an empty secret file: the log remote needs no ssh key
    if settings.known_hosts_file is not None:
        hosts, checking = settings.known_hosts_file, "yes"
    else:  # trust on first use, remembered on the volume
        hosts, checking = settings.data / "known_hosts", "accept-new"
    options = [
        "-o",
        "BatchMode=yes",
        "-o",
        f"UserKnownHostsFile={hosts}",
        "-o",
        f"StrictHostKeyChecking={checking}",
    ]
    if not settings.deploy_key_files:  # one key for every remote, as before 0148
        env["GIT_SSH_COMMAND"] = (
            f"ssh -i {default} -o IdentitiesOnly=yes -o BatchMode=yes "
            f"-o UserKnownHostsFile={hosts} -o StrictHostKeyChecking={checking}"
        )
        return
    remotes: list[tuple[str, Path | None]] = []
    if settings.log_remote is not None:
        remotes.append((settings.log_remote, default))
    for i, (remote, source) in enumerate(
        zip(settings.log_remotes, settings.deploy_key_files, strict=True), start=1
    ):
        remotes.append(
            (remote, _private_copy(source, settings.runtime / f"deploy_key_{i}", settings))
        )
    keys = settings.runtime / "ssh_keys.json"
    ssh.write_map(keys, remotes, default, options)
    env["GIT_SSH_COMMAND"] = ssh.command(keys)
    env["GIT_SSH_VARIANT"] = "ssh"  # git passes OpenSSH options to the wrapper


def _private_copy(source: Path | None, target: Path, settings: Settings) -> Path | None:
    """`source` copied to `target` with mode 0600 (ssh refuses a key others can
    read); None for no file or an empty one."""
    if source is None or not source.read_bytes().strip():
        return None
    settings.runtime.mkdir(parents=True, exist_ok=True, mode=0o700)
    target.unlink(missing_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(source.read_bytes())
    return target


def ensure_home(settings: Settings) -> Home:
    """The node home, created on first start, in hosted mode at the settings' origin."""
    home = Home(settings.home)
    if not home.exists():
        settings.home.mkdir(parents=True, exist_ok=True)
        config = home.init(settings.node)
        log.info("created node %s (key %s)", config.node, config.key)
    config = home.load()
    if config.hosted != settings.origin:
        config.hosted = settings.origin
        home.save(config)
    _clickup_token(settings, home)
    _shortcut_token(settings, home)
    return home


def _clickup_token(settings: Settings, home: Home) -> None:
    """The ClickUp token every team falls back on, from `AGATHA_CLICKUP_TOKEN_FILE`
    (docs/decisions/0188): copied to the home's secrets with mode 0600 on each start,
    and removed when the variable is gone."""
    from agatha_node.clickup import set_token

    path = home.clickup_token_path()
    source = settings.clickup_token_file
    token = source.read_text(encoding="utf-8").strip() if source is not None else ""
    if token:
        set_token(home, None, token)
    else:
        path.unlink(missing_ok=True)


def _shortcut_token(settings: Settings, home: Home) -> None:
    """The Shortcut token every team falls back on, from `AGATHA_SHORTCUT_TOKEN_FILE`
    (docs/decisions/0192): copied as the ClickUp one is."""
    from agatha_node.shortcut import set_token

    source = settings.shortcut_token_file
    token = source.read_text(encoding="utf-8").strip() if source is not None else ""
    if token:
        set_token(home, None, token)
    else:
        home.shortcut_token_path().unlink(missing_ok=True)


def github_auth_env(token: str | None) -> dict[str, str]:
    """git configuration, by environment, that sends the token to github.com only."""
    if not token:
        return {}
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
    }


class Preparer:
    """The `prepare` step of the sync loop: join the team, update the checkouts."""

    def __init__(
        self,
        settings: Settings,
        home: Home,
        clock: Callable[[], float] = time.monotonic,
        clone_url: Callable[[str], str] | None = None,
    ) -> None:
        self.settings = settings
        self.home = home
        self.clock = clock
        self.clone_url = clone_url or (lambda slug: f"https://{slug}.git")
        self.next_pull = clock()

    def __call__(self) -> None:
        team = self.ensure_team()
        if team is None or not self.settings.repos or self.clock() < self.next_pull:
            return
        env = github_auth_env(token_from_environment())
        for slug in self.settings.repos:
            try:
                self.ensure_repo(team, slug, env)
            except (GitError, ConfigError) as exc:
                log.warning("repository %s not updated: %s", slug, exc)
        self.next_pull = self.clock() + max(self.settings.ingest_interval, 1.0)

    def ensure_team(self) -> str | None:
        """The team of `AGATHA_LOG_REMOTE`, joined when it is not in the config yet, and
        the logs of `AGATHA_LOG_REMOTES` (an organization's other logs), joined too."""
        remote, person = self.settings.log_remote, self.settings.person
        if remote is None or person is None:
            return None
        for other in self.settings.log_remotes:
            self._ensure_log(other, person)
        return self._ensure_log(remote, person)

    def _ensure_log(self, remote: str, person: str) -> str | None:
        config = self.home.load()
        for name, team in config.teams.items():
            if team.log_remote == remote:
                return name
        try:
            team_id, result = join(self.home, remote, person)
        except (SyncError, ConfigError) as exc:
            log.warning("cannot join the team log yet: %s", exc)
            return None
        log.info("joined team %s: %d events imported", team_id, result.imported_total)
        return team_id

    def ensure_repo(self, team: str, slug: str, env: dict[str, str]) -> Path:
        host, owner, name = split_slug(slug)
        root = self.settings.repos_dir / host / owner / name
        if not (root / ".git").is_dir():
            if root.exists():
                shutil.rmtree(root)  # an interrupted clone; never a node file
            root.parent.mkdir(parents=True, exist_ok=True)
            # Without old blobs: ingestion and planning read commits (of every branch)
            # and trees, and the checkout fetches the blobs of its own files only
            # (docs/decisions/0186).
            git(
                root.parent,
                "clone",
                "--quiet",
                "--filter=blob:none",
                self.clone_url(slug),
                name,
                env=env,
            )
        else:
            git(root, "pull", "--ff-only", "--quiet", env=env)
        try:
            link = read_link(root)
        except ConfigError:
            link = None
        if link is None:
            write_link(root, RepoLink(team=team, repo=slug))
        elif link.team != team or link.repo != slug:
            raise ConfigError(f"{root} is linked as {link.repo} in {link.team}, not {slug}")
        config = self.home.load()
        if str(root) not in config.teams[team].repos:
            config.teams[team].repos.append(str(root))
            self.home.save(config)
        return root
