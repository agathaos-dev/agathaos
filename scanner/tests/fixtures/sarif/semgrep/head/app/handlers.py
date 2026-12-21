"""Handlers of a tiny app: the Semgrep SARIF fixture's head commit."""

import hashlib
import subprocess


def run(command: str) -> int:
    return subprocess.call(command, shell=True)


def digest(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def evaluate(expression: str) -> object:
    return eval(expression)


def fingerprint(data: bytes) -> str:
    return hashlib.md5(data, usedforsecurity=False).hexdigest()
