"""git's ssh command when each log remote has its own deploy key (docs/decisions/0148).

GitHub refuses to reuse a deploy key across repositories, so a server holding an
organization log and project logs needs one key per log. `prepare_environment`
writes a map of remote to key in the runtime directory and points
`GIT_SSH_COMMAND` here:

    python -m agatha_server.ssh <map.json> [ssh options] <host> <command>

git appends the host and the remote command (`git-upload-pack '<path>'`,
`git-receive-pack '<path>'`); the key of the remote with that host and path is
added with `-i` and `ssh` runs with the rest unchanged. A remote not in the map
uses the default key (`AGATHA_GIT_SSH_KEY_FILE`).
"""

from __future__ import annotations

import json
import os
import shlex
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Remote:
    host: str
    path: str


def ssh_remote(url: str) -> Remote | None:
    """Host and path of an ssh git URL (`ssh://[user@]host[:port]/path` or
    `[user@]host:path`), None for anything else (a local path, https)."""
    if url.startswith("ssh://"):
        parts = urlsplit(url)
        if not parts.hostname:
            return None
        return Remote(parts.hostname, _path(parts.path))
    if "://" in url:
        return None  # https, git, file: no ssh key
    host, colon, path = url.partition(":")
    if not colon or not host or "/" in host:
        return None  # a local path: git treats a slash before the colon as one
    return Remote(_host(host), _path(path))


def requested(argv: Sequence[str]) -> Remote | None:
    """The remote an ssh invocation by git asks for: its last two arguments are the
    host and the command, whose second word is the repository path."""
    if len(argv) < 2:
        return None
    try:
        words = shlex.split(argv[-1])
    except ValueError:
        return None
    if len(words) != 2 or not words[0].startswith("git-"):
        return None
    return Remote(_host(argv[-2]), _path(words[1]))


def key_for(keys: Mapping[str, Any], argv: Sequence[str]) -> str | None:
    """The key file for this invocation, from a map written by `write_map`."""
    asked = requested(argv)
    for entry in keys.get("remotes", []):
        if asked == Remote(entry["host"], entry["path"]):
            return cast("str | None", entry["key"])
    return cast("str | None", keys.get("default"))


def write_map(
    target: Path,
    remotes: Sequence[tuple[str, Path | None]],
    default: Path | None,
    options: Sequence[str],
) -> None:
    """Write the remote-to-key map, mode 0600; `remotes` pairs URLs and key copies."""
    entries = []
    for url, key in remotes:
        remote = ssh_remote(url)
        if remote is not None:
            entries.append({"host": remote.host, "path": remote.path, "key": _str(key)})
    body = {"remotes": entries, "default": _str(default), "options": list(options)}
    target.unlink(missing_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(body, f, indent=2)


def command(map_file: Path) -> str:
    """The `GIT_SSH_COMMAND` that runs this module with `map_file`."""
    return shlex.join([sys.executable, "-m", "agatha_server.ssh", str(map_file)])


def main(argv: Sequence[str]) -> int:
    if not argv:
        print("usage: python -m agatha_server.ssh MAP [ssh arguments]", file=sys.stderr)
        return 2
    keys = json.loads(Path(argv[0]).read_text())
    rest = list(argv[1:])
    key = key_for(keys, rest)
    identity = ["-i", key, "-o", "IdentitiesOnly=yes"] if key is not None else []
    os.execvp("ssh", ["ssh", *identity, *keys.get("options", []), *rest])
    return 1  # not reached


def _host(host: str) -> str:
    return host.rpartition("@")[2].lower()


def _path(path: str) -> str:
    return path.strip("/")


def _str(path: Path | None) -> str | None:
    return None if path is None else str(path)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
