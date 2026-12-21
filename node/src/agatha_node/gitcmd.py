"""Run git through subprocess (docs/decisions/0031)."""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path

MAX_OUTPUT = 64 * 2**20  # bytes of a git command's output this process reads
MAX_STDERR = 64 * 2**10


class GitError(Exception):
    """A git command failed; `stderr` holds git's message."""

    def __init__(self, args: list[str], returncode: int, stderr: str) -> None:
        super().__init__(f"git {' '.join(args)} failed ({returncode}): {stderr.strip()}")
        self.returncode = returncode
        self.stderr = stderr


def git(
    cwd: Path | str,
    *args: str,
    input_text: str | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    """Run `git args` in `cwd` without prompts; return stdout. Raises GitError."""
    return git_bytes(
        cwd, *args, input_bytes=None if input_text is None else input_text.encode(), env=env
    ).decode()


def git_bytes(
    cwd: Path | str,
    *args: str,
    input_bytes: bytes | None = None,
    env: Mapping[str, str] | None = None,
) -> bytes:
    """`git` with bytes in and out (object contents).

    git writes to temporary files, not pipes, and at most `MAX_OUTPUT` bytes are read
    back (`MAX_STDERR` of its messages): a command printing more raises GitError
    instead of growing this process (docs/decisions/0186)."""
    full_env = {**os.environ, "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0", **(env or {})}
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        result = subprocess.run(
            ["git", *args],
            cwd=cwd,
            env=full_env,
            input=input_bytes,
            stdin=None if input_bytes is not None else subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            check=False,
        )
        err_size = err.seek(0, os.SEEK_END)
        err.seek(max(0, err_size - MAX_STDERR))
        stderr = err.read().decode(errors="replace")
        if result.returncode != 0:
            raise GitError(list(args), result.returncode, stderr)
        size = out.seek(0, os.SEEK_END)
        if size > MAX_OUTPUT:
            raise GitError(list(args), 0, f"output of {size} bytes, over {MAX_OUTPUT}")
        out.seek(0)
        return out.read()


def node_identity(node: str) -> list[str]:
    """`-c` options for commits made by the node itself (log commits)."""
    return [
        "-c",
        f"user.name=agatha {node}",
        "-c",
        f"user.email={node}@agatha.invalid",
        "-c",
        "commit.gpgsign=false",
    ]
