"""Word phrases (P15.23, docs/decisions/0169): the derivation is fixed by the vectors."""

import hashlib
from importlib.resources import files

import pytest
from agatha_node import keyrequest, phrase

# The BIP39 English wordlist, as published at
# https://github.com/bitcoin/bips/blob/master/bip-0039/english.txt
BIP39_ENGLISH_SHA256 = "2f5eed53a4727b4bf8880d8f3f199efc90e58503646d9ff8eff3a2ed3b24dbda"


def test_the_wordlist_is_bip39_english() -> None:
    data = files("agatha_node").joinpath(phrase.WORDLIST).read_bytes()
    assert hashlib.sha256(data).hexdigest() == BIP39_ENGLISH_SHA256 == phrase.WORDLIST_SHA256
    words = phrase.wordlist()
    assert len(words) == len(set(words)) == 2**phrase.BITS_PER_WORD
    assert words[0] == "abandon" and words[-1] == "zoo"
    # Every word is told apart by its first four letters (BIP39's own property).
    assert len({w[:4] for w in words}) == len(words)


@pytest.mark.parametrize(
    ("digest", "count", "expected"),
    [
        (bytes(32), 4, "abandon abandon abandon abandon"),
        (b"\xff" * 32, 4, "zoo zoo zoo zoo"),
        # The first 88 bits of BIP39's own test vectors (entropy 7f.., 80..), whose
        # first eight mnemonic words carry no checksum bit.
        (b"\x7f" * 16, 8, "legal winner thank year wave sausage worth useful"),
        (b"\x80" * 16, 8, "letter advice cage absurd amount doctor acoustic avoid"),
    ],
)
def test_words_read_11_bits_each_from_the_start(digest: bytes, count: int, expected: str) -> None:
    assert phrase.words(digest, count) == expected


# Recorded: changing any of these changes what people compare, and needs a new decision.
DRAFT_VECTORS = {
    "sha256:1dab359601d64ac8f0826f8eb6dd3d06cc69beb9893f770df2506a5e5ce5ac53":
        "buffalo fluid grain admit",
    "sha256:e40aa9cd38175960a211db1ff132f615469c61b390807ea53da7d20cd167a838":
        "tomato fetch infant ice",
}  # fmt: skip


@pytest.mark.parametrize(("event_id", "expected"), sorted(DRAFT_VECTORS.items()))
def test_a_draft_phrase_is_four_words_of_its_id(event_id: str, expected: str) -> None:
    assert phrase.of_id(event_id) == expected
    assert phrase.of_id(event_id) == phrase.of_id(event_id.removeprefix("sha256:"))


def test_a_draft_phrase_compares_more_bits_than_the_short_id() -> None:
    assert phrase.DRAFT_WORDS * phrase.BITS_PER_WORD >= 4 * 8  # 44 >= 32 (drafts.SHORT hex)
    hex_bits = keyrequest.FINGERPRINT_HEX * 4
    assert phrase.FINGERPRINT_WORDS * phrase.BITS_PER_WORD >= hex_bits  # 88 >= 80


def test_a_fingerprint_phrase_is_eight_words_of_the_fingerprint_digest() -> None:
    request = keyrequest.KeyRequest("tm_acme", "p_ana", "k_ana_0123abcd", "BAAAA")
    assert request.fingerprint == "1eb8 291c 49cf bf29 45b1"
    assert request.phrase == "burger scout either near winner net bitter cover"
    # The words start where the hex starts: the first 11 bits of 1eb8 name "burger".
    assert phrase.wordlist().index("burger") == int("1eb8", 16) >> 5
    assert request.to_doc()["phrase"] == request.phrase


def test_a_digest_too_short_for_the_words_is_refused() -> None:
    with pytest.raises(ValueError, match="need 44 bits"):
        phrase.words(b"\x00" * 5, 4)
