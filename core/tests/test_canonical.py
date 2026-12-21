"""Canonical form beyond the spec vectors: strict parsing and edge cases."""

import pytest
from agatha_core.canonical import FormatError, canonical_bytes, canonical_json, parse_json


def test_bool_is_not_an_integer() -> None:
    assert canonical_bytes({"a": True, "b": 1}) == b'{"a":true,"b":1}'


def test_lone_surrogate_is_rejected() -> None:
    with pytest.raises(FormatError, match="surrogate"):
        canonical_bytes({"v": "\ud800"})


def test_non_text_key_is_rejected() -> None:
    with pytest.raises(FormatError, match="keys must be text"):
        canonical_bytes({1: "x"})


def test_tuple_is_not_json() -> None:
    with pytest.raises(FormatError, match="unsupported type tuple"):
        canonical_bytes({"v": (1, 2)})


def test_parse_rejects_duplicate_keys() -> None:
    with pytest.raises(FormatError, match="duplicate key"):
        parse_json(b'{"a":1,"a":2}')


@pytest.mark.parametrize("text", ["NaN", "Infinity", "-Infinity"])
def test_parse_rejects_non_finite_constants(text: str) -> None:
    with pytest.raises(FormatError):
        parse_json(f'{{"v":{text}}}'.encode())


def test_parse_rejects_invalid_utf8_and_json() -> None:
    with pytest.raises(FormatError):
        parse_json(b'{"v":"\xff"}')
    with pytest.raises(FormatError):
        parse_json(b'{"v":')


def test_parse_accepts_floats_but_canonical_rejects_them() -> None:
    value = parse_json(b'{"v":1.0}')
    with pytest.raises(FormatError, match="non-integer"):
        canonical_bytes(value)


def test_canonical_json_is_text() -> None:
    assert canonical_json({"b": [1, "é"], "a": {}}) == '{"a":{},"b":[1,"é"]}'
