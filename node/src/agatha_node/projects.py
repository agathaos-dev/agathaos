"""Which project a command, the MCP server or a hook acts on (spec 08, "Project
selection on a node").

Every caller resolves the same way, first match wins:

1. `--project P` (alias of `--team`) on the command line;
2. `AGATHA_PROJECT` in the environment;
3. the `.agatha/repo.toml` of the git repository holding the working directory,
   read from the main checkout for a worktree;
4. the only project on this node;
5. otherwise a refusal that lists the projects. Never a guess.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from agatha_node.config import Config, ConfigError, TeamConfig
from agatha_node.repos import RepoLink

PROJECT_ENV = "AGATHA_PROJECT"


def from_link(config: Config, link: RepoLink, where: Path | str) -> str:
    """The project a repository's `repo.toml` selects, checked against this node."""
    found = config.teams.get(link.team)
    if found is None:
        raise ConfigError(
            f"{where} is linked to project {link.team}, which is not on this node; "
            f"pass --project or set {PROJECT_ENV}"
        )
    if link.organization is not None and found.organization != link.organization:
        raise ConfigError(
            f"{where} is linked to project {link.team} of {link.organization}, but this "
            f"node holds {link.team} in {found.organization or 'no organization'}"
        )
    return link.team


def pick(
    config: Config,
    flag: str | None,
    environ: Mapping[str, str],
    link: tuple[RepoLink, Path] | None,
) -> str | None:
    """Steps 1 to 3: the project named on the command line, in the environment or by
    the repository (`link`: its `repo.toml` and root); None when none names one."""
    if flag:
        return flag
    env = environ.get(PROJECT_ENV)
    if env:
        return env
    if link is not None:
        return from_link(config, *link)
    return None


def select(
    config: Config,
    flag: str | None,
    environ: Mapping[str, str],
    link: tuple[RepoLink, Path] | None,
) -> tuple[str, TeamConfig]:
    """The project and its config, by the order above (`Config.team` does steps 4-5)."""
    return config.team(pick(config, flag, environ, link))


def pick_here(
    config: Config, flag: str | None, environ: Mapping[str, str], path: Path | str
) -> str | None:
    """`pick` from a working directory."""
    from agatha_node.gateway import find_repo

    repo = None
    if not (flag or environ.get(PROJECT_ENV)):
        try:
            repo = find_repo(path)
        except OSError:  # no git on PATH: no repository to read
            repo = None
    return pick(config, flag, environ, (repo.link, repo.root) if repo else None)


def select_here(
    config: Config, flag: str | None, environ: Mapping[str, str], path: Path | str
) -> tuple[str, TeamConfig]:
    """`select` from a working directory."""
    return config.team(pick_here(config, flag, environ, path))
