"""Word phrases people compare across screens instead of hex (P15.23, docs/decisions/0169).

A phrase is the leading bits of a digest, 11 bits per word, read as words of the
BIP39 English wordlist (2048 words, MIT, `bip39-english.txt`, SHA-256 pinned in the
tests). The node computes every phrase; the CLI prints it and the API returns it, so
the web shows what the node computed and has no copy of the derivation.

    draft phrase        4 words: the first 44 bits of the event id, a SHA-256
                        digest (the short id compares 32)
    fingerprint phrase  8 words: the first 88 bits of a key request's fingerprint
                        digest (`keyrequest`; its hex fingerprint compares 80)

Phrases are the node's, never in the log: no event carries one.
"""

from __future__ import annotations

import hashlib
from functools import cache
from importlib.resources import files

WORDLIST = "bip39-english.txt"
WORDLIST_SHA256 = "2f5eed53a4727b4bf8880d8f3f199efc90e58503646d9ff8eff3a2ed3b24dbda"
BITS_PER_WORD = 11
DRAFT_WORDS = 4
FINGERPRINT_WORDS = 8


@cache
def wordlist() -> tuple[str, ...]:
    data = files("agatha_node").joinpath(WORDLIST).read_bytes()
    if hashlib.sha256(data).hexdigest() != WORDLIST_SHA256:
        raise RuntimeError(f"{WORDLIST} is not the BIP39 English wordlist")
    return tuple(data.decode("ascii").split())


def words(digest: bytes, count: int) -> str:
    """The first `count` * 11 bits of `digest`, as `count` words joined by spaces."""
    bits = count * BITS_PER_WORD
    if bits > len(digest) * 8:
        raise ValueError(f"{count} words need {bits} bits, the digest has {len(digest) * 8}")
    value = int.from_bytes(digest, "big") >> (len(digest) * 8 - bits)
    found = wordlist()
    mask = (1 << BITS_PER_WORD) - 1
    return " ".join(
        found[(value >> (BITS_PER_WORD * (count - 1 - i))) & mask] for i in range(count)
    )


def of_id(event_id: str) -> str:
    """The draft phrase of an event id (`sha256:<hex>`): what the CLI and the page show."""
    return words(bytes.fromhex(event_id.removeprefix("sha256:")), DRAFT_WORDS)
