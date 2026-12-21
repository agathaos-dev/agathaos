"""The `agatha-scan` binary, as the node runs it (docs/specs/05-scanner-rules-gates.md).

The scanner produces code facts and evidence payloads; the node emits them. It
is found as `--scanner`, else `$AGATHA_SCAN`, else `agatha-scan` on PATH.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agatha_node.config import ConfigError

SCANNER = "agatha-scan"
SCANNER_ENV = "AGATHA_SCAN"


class ScannerError(Exception):
    """The scanner ran and failed; the message is what it said."""


@dataclass(frozen=True)
class Output:
    stdout: bytes
    notes: list[str]  # stderr lines, for the person running the node


def find(explicit: str | None = None) -> Path:
    """The scanner binary: `explicit`, `$AGATHA_SCAN` or `agatha-scan` on PATH."""
    named = explicit or os.environ.get(SCANNER_ENV)
    if named:
        path = Path(named)
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ConfigError(f"{path} is not an executable agatha-scan")
        return path
    found = shutil.which(SCANNER)
    if found is None:
        raise ConfigError(
            f"{SCANNER} not found: build scanner/ (cargo build --release) and put it on "
            f"PATH, set {SCANNER_ENV}, or pass --scanner"
        )
    return Path(found)


def run(scanner: Path, *args: str, env: Mapping[str, str] | None = None) -> Output:
    """Run the scanner (in `env`, else this process's); ScannerError if it fails."""
    try:
        done = subprocess.run([str(scanner), *args], env=env, capture_output=True, check=False)
    except OSError as exc:
        raise ScannerError(f"cannot run {scanner}: {exc}") from exc
    lines = done.stderr.decode(errors="replace").splitlines()
    if done.returncode != 0:
        raise ScannerError("\n".join(lines) or f"{scanner} exited with {done.returncode}")
    return Output(done.stdout, lines)
