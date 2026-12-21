"""Redaction of agent content before it is stored (docs/specs/03-mcp-and-hooks.md).

Removes values matching common secret formats (cloud and forge tokens, API
keys, JWTs, private key blocks, credentials in URLs and connection strings,
`password=`-style assignments, bearer tokens) and every value of an environment
variable whose name contains KEY, TOKEN, SECRET or PASSWORD. Applied to every
string of an agent draft, recursively.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any

MARK = "[REDACTED]"
SENSITIVE_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD", re.IGNORECASE)
MIN_ENV_VALUE = 6  # shorter values ("1", "true") would erase ordinary text

_PATTERNS = [
    # Private key blocks (PEM / OpenSSH).
    re.compile(
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----", re.S
    ),
    # Cloud and forge tokens with a recognizable prefix.
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35,}"),
    re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bnpm_[A-Za-z0-9]{36}\b"),
    # JSON Web Tokens.
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    # Authorization headers.
    re.compile(r"(?i)\b(?:bearer|basic|token)\s+[A-Za-z0-9._~+/=-]{16,}"),
]
# Credentials inside URLs: scheme://user:password@host -> keep user and host.
_URL_PASSWORD = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^/\s:@]*:)([^@\s/]+)(@)")
# key=value / key: value assignments of sensitive names.
_ASSIGNMENT = re.compile(
    r"(?i)\b([A-Za-z0-9_.-]*(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key)"
    r"[A-Za-z0-9_.-]*[\"']?\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&]+)"
)
# Connection-string fields: Password=...; (ADO.NET, JDBC, ODBC).
_CONN_FIELD = re.compile(r"(?i)\b((?:password|pwd)\s*=\s*)([^;\s]+)")


def env_secrets(environ: Mapping[str, str] | None = None) -> list[str]:
    """Values of sensitive environment variables, longest first."""
    env = os.environ if environ is None else environ
    values = {v for k, v in env.items() if SENSITIVE_NAME.search(k) and len(v) >= MIN_ENV_VALUE}
    return sorted(values, key=len, reverse=True)


def redact(text: str, secrets: list[str] | None = None) -> str:
    """`text` with secret values replaced by [REDACTED]."""
    for value in secrets if secrets is not None else env_secrets():
        text = text.replace(value, MARK)
    for pattern in _PATTERNS:
        text = pattern.sub(MARK, text)
    text = _URL_PASSWORD.sub(lambda m: m.group(1) + MARK + m.group(3), text)
    text = _CONN_FIELD.sub(lambda m: m.group(1) + MARK, text)
    text = _ASSIGNMENT.sub(lambda m: m.group(1) + MARK, text)
    return text


def redact_value(value: Any, secrets: list[str] | None = None) -> Any:
    """Redact every string (keys too) inside JSON-like data."""
    found = env_secrets() if secrets is None else secrets
    if isinstance(value, str):
        return redact(value, found)
    if isinstance(value, list):
        return [redact_value(v, found) for v in value]
    if isinstance(value, dict):
        return {redact(str(k), found): redact_value(v, found) for k, v in value.items()}
    return value
