"""A small TOML writer for the node's config files (docs/decisions/0030).

Supports what the config uses: tables (nested, written as `[a.b]` headers)
holding string, integer, boolean and string-array values. Anything else raises
`TypeError`, so a config never silently loses data.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")


def _key(name: str) -> str:
    return name if _BARE_KEY.fullmatch(name) else _string(name)


def _string(value: str) -> str:
    # A JSON string is a valid TOML basic string; DEL is escaped too because
    # TOML forbids it unescaped.
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def _value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, list | tuple) and all(isinstance(v, str) for v in value):
        return "[" + ", ".join(_string(v) for v in value) + "]"
    raise TypeError(f"unsupported TOML value: {value!r}")


def _table(path: list[str], table: Mapping[str, Any], out: list[str]) -> None:
    subtables = [(k, v) for k, v in table.items() if isinstance(v, Mapping)]
    scalars = [(k, v) for k, v in table.items() if not isinstance(v, Mapping)]
    if path and (scalars or not subtables):
        if out:
            out.append("")
        out.append("[" + ".".join(_key(p) for p in path) + "]")
    for name, value in scalars:
        out.append(f"{_key(name)} = {_value(value)}")
    for name, value in subtables:
        _table([*path, name], value, out)


def dumps(doc: Mapping[str, Any]) -> str:
    """Serialize a document: each table's values, then its subtables."""
    out: list[str] = []
    _table([], doc, out)
    return "\n".join(out) + "\n"
