"""Canonical form of agatha/v0 values: RFC 8785 restricted to integers, NFC text and no null.

Port of `spec/reference/agatha_ref.py`; error messages are the reference's, so
`spec/vectors/canonicalization.json` can compare them.
"""

from __future__ import annotations

import json
import unicodedata
from json.encoder import encode_basestring
from typing import Any

MAX_SAFE_INT = 2**53 - 1

type JSON = bool | int | float | str | list[JSON] | dict[str, JSON] | None


class FormatError(ValueError):
    """The value cannot be represented in agatha/v0."""


def check_value(value: object, path: str = "$") -> None:
    """Raise FormatError unless the value is in the agatha/v0 subset of JSON."""
    if value is None:
        raise FormatError(f"{path}: null is not allowed; omit the field")
    if isinstance(value, bool):
        return
    if isinstance(value, int):
        if not -MAX_SAFE_INT <= value <= MAX_SAFE_INT:
            raise FormatError(f"{path}: integer out of safe range")
        return
    if isinstance(value, float):
        raise FormatError(f"{path}: non-integer numbers are not allowed")
    if isinstance(value, str):
        _check_text(value, path, "text")
        return
    if isinstance(value, list):
        for i, item in enumerate(value):
            check_value(item, f"{path}[{i}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise FormatError(f"{path}: keys must be text")
            _check_text(key, f"{path}.{key}", "key")
            check_value(item, f"{path}.{key}")
        return
    raise FormatError(f"{path}: unsupported type {type(value).__name__}")


def _check_text(text: str, path: str, what: str) -> None:
    if text.isascii():
        return  # ASCII text is NFC and has no surrogates
    if not unicodedata.is_normalized("NFC", text):
        raise FormatError(f"{path}: {what} is not NFC")
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in text):
        raise FormatError(f"{path}: {what} contains a lone surrogate")


def _utf16_key(text: str) -> bytes:
    # RFC 8785 sorts object keys by their UTF-16 code units.
    return text.encode("utf-16-be")


def _serialize(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        # json.dumps(value, ensure_ascii=False) without building an encoder: ECMAScript
        # escaping, short escapes for \b \f \n \r \t, \u00xx (lowercase hex) for other
        # controls, the rest literal.
        return encode_basestring(value)
    if isinstance(value, list):
        return "[" + ",".join(_serialize(v) for v in value) + "]"
    items = sorted(value.items(), key=lambda kv: _utf16_key(kv[0]))
    return "{" + ",".join(_serialize(k) + ":" + _serialize(v) for k, v in items) + "}"


class _Unusual(Exception):
    """`_fast` met a value it leaves to `check_value` and `_serialize`."""


def _fast(value: Any) -> str:
    """Check and serialize in one pass, for plain types and text that needs no
    normalization check; anything else raises `_Unusual`."""
    kind = type(value)
    if kind is str:
        if not value.isascii():
            raise _Unusual
        return encode_basestring(value)
    if kind is dict:
        keys = list(value)
        for key in keys:
            if type(key) is not str or not key.isascii():
                raise _Unusual
        # ASCII keys sort the same by UTF-16 code units and by code points.
        keys.sort()
        return "{" + ",".join(encode_basestring(k) + ":" + _fast(value[k]) for k in keys) + "}"
    if kind is list:
        return "[" + ",".join(_fast(v) for v in value) + "]"
    if kind is int:
        if not -MAX_SAFE_INT <= value <= MAX_SAFE_INT:
            raise _Unusual
        return str(value)
    if kind is bool:
        return "true" if value else "false"
    raise _Unusual


def canonical_json(value: object) -> str:
    """Canonical text of any agatha/v0 value."""
    try:
        return _fast(value)
    except _Unusual:
        pass
    check_value(value)  # the reference's checks, in its order, with its messages
    return _serialize(value)


def canonical_bytes(value: object) -> bytes:
    """Canonical UTF-8 bytes of any agatha/v0 value."""
    return canonical_json(value).encode("utf-8")


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise FormatError(f"duplicate key {key!r}")
        out[key] = value
    return out


def _no_constant(name: str) -> Any:
    raise FormatError(f"{name} is not allowed")


def parse_json(raw: bytes | str) -> Any:
    """Parse JSON strictly: UTF-8, no duplicate keys, no NaN or Infinity.

    The result is not checked against the agatha/v0 subset; use check_value or
    canonical_bytes for that.
    """
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        return json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
    except FormatError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FormatError(f"not valid JSON: {exc}") from exc
