"""Linked code repositories: slugs and `<repo>/.agatha/repo.toml`."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from agatha_node import tomlw
from agatha_node.config import ConfigError, check_organization, write_private
from agatha_node.gitcmd import GitError, git

_SCP_LIKE = re.compile(r"(?:[^@/]+@)?([^:/]+):(?!//)(.+)")


def repo_slug(url: str) -> str | None:
    """Spec section 7 form of a remote URL: host/path, lowercase, no scheme or `.git`.

    Returns None for local paths, which have no host.
    """
    url = url.strip()
    if "://" in url:
        parts = urlsplit(url)
        if parts.scheme == "file" or not parts.hostname:
            return None
        host, path = parts.hostname, parts.path
    else:
        match = _SCP_LIKE.fullmatch(url)
        if match is None or url.startswith(("/", ".")):
            return None
        host, path = match.group(1), match.group(2)
    path = path.strip("/").removesuffix(".git").strip("/")
    if not path:
        return None
    return f"{host}/{path}".lower()


def check_slug(slug: str) -> str:
    if slug != slug.lower() or "://" in slug or slug.endswith(".git") or "/" not in slug:
        raise ConfigError(f"repo {slug!r} must be host/path, lowercase, without scheme or .git")
    return slug


@dataclass
class RepoLink:
    team: str
    repo: str
    forge: str = "github"
    # The project's organization (spec 08), checked against the node's config.
    organization: str | None = None

    def to_doc(self) -> dict[str, str]:
        doc = {"team": self.team, "repo": self.repo, "forge": self.forge}
        if self.organization is not None:
            doc["organization"] = self.organization
        return doc


def link_path(root: Path) -> Path:
    return root / ".agatha" / "repo.toml"


def repo_root(path: Path) -> Path:
    try:
        return Path(git(path, "rev-parse", "--show-toplevel").strip())
    except GitError as exc:
        raise ConfigError(f"{path} is not inside a git repository") from exc


def write_link(root: Path, link: RepoLink) -> Path:
    target = link_path(root)
    write_private(target, tomlw.dumps(link.to_doc()))
    target.chmod(0o644)  # shared with the team; holds no secret
    return target


def read_link(root: Path) -> RepoLink:
    target = link_path(root)
    if not target.exists():
        raise ConfigError(f"{root} is not linked; run `agatha repo link` there")
    try:
        doc = tomllib.loads(target.read_text(encoding="utf-8"))
        organization = doc.get("organization")
        if organization is not None:
            check_organization(str(organization))
        return RepoLink(
            team=str(doc["team"]),
            repo=check_slug(str(doc["repo"])),
            forge=str(doc.get("forge", "github")),
            organization=None if organization is None else str(organization),
        )
    except (tomllib.TOMLDecodeError, KeyError) as exc:
        raise ConfigError(f"{target}: {exc}") from exc


def origin_slug(root: Path) -> str | None:
    try:
        return repo_slug(git(root, "remote", "get-url", "origin"))
    except GitError:
        return None


def git_dirs(root: Path) -> tuple[Path, Path] | None:
    """A checkout's git directory and the common directory its worktrees share."""
    try:
        found = git(
            root, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"
        ).split("\n")
    except GitError:
        return None
    return Path(found[0]).resolve(), Path(found[1]).resolve()


def checkouts(root: Path) -> list[Path]:
    """The checkouts of the clone holding `root`, as `git worktree list` gives them: its
    main checkout first (a bare clone has none), then its linked worktrees."""
    try:
        listed = git(root, "worktree", "list", "--porcelain")
    except GitError:
        return []
    found = []
    for block in listed.split("\n\n"):
        lines = block.splitlines()
        if lines and lines[0].startswith("worktree ") and "bare" not in lines:
            found.append(Path(lines[0].removeprefix("worktree ")))
    return found


def main_checkout(root: Path) -> Path:
    """The main working tree of the clone holding `root` (`root` itself when it is bare).

    Claude Code reads `.claude/settings.local.json` there for every worktree, and
    `claude mcp add --scope local` stores a worktree's server under it.
    """
    first = git(root, "worktree", "list", "--porcelain").split("\n\n", 1)[0].splitlines()
    if not first or "bare" in first:
        return root
    return Path(first[0].removeprefix("worktree "))


def current_branch(root: Path) -> str | None:
    """The branch checked out at `root`; None on a detached HEAD."""
    try:
        return git(root, "symbolic-ref", "--quiet", "--short", "HEAD").strip() or None
    except GitError:
        return None


def default_branches(root: Path) -> tuple[str, ...]:
    """`origin`'s default branch when the clone knows it (`origin/HEAD`), else main and master."""
    try:
        ref = git(root, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    except GitError:
        return ("main", "master")
    return (ref.strip().removeprefix("origin/"),)
