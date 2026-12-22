# 0169. Words to compare instead of hex: drafts, invites and registrations

- Status: Accepted
- Date: 2026-11-01
- Source: Agatha task "Readable fingerprint phrase shown identically by
  the CLI and the web for drafts, invites and registrations"
  (`sha256:1dab3596…`), session `sha256:756714cb…`. The maintainer chose the task on
  2026-11-01 (UX v1 closing round, part C).

## Context

Two security comparisons asked people to compare hex across screens:

- A draft's **short id**, the first 8 hex digits of its event id (32 bits):
  the CLI prints it and the Drafts to sign page shows it, so the person signs
  the event the terminal made (decision 0036, spec question 0006).
- A key request's **fingerprint**, 5 groups of 4 hex digits (80 bits) of
  SHA-256("agatha-node:key-request:" + canonical JSON of team, person, key,
  public key) (decision 0129): the person's node and the admin's node both
  print it, and the two people compare it out loud. The admin's inbox item for
  a passkey made through an email invitation (decision 9fbbca7d) shows it too.

Reading and comparing hex digit by digit is slow and error-prone. Words are
read and said out loud more reliably.

## Decision

- **Wordlist:** the BIP39 English wordlist, 2048 words (11 bits each), MIT,
  copied verbatim to `node/src/agatha_node/bip39-english.txt` from
  bitcoin/bips. Its SHA-256 (`2f5eed53…24dbda`) is pinned in the code and the
  tests. It was made for this job: common English words, 3 to 8 letters, each
  one told apart by its first four letters, no two easily confused.
- **Derivation:** the leading bits of a digest, 11 per word, most significant
  first (`agatha_node.phrase.words`). It is the BIP39 mapping without the
  checksum, so the first words of BIP39's own test vectors pin it independently
  (`node/tests/test_phrase.py`).
- **Draft phrase:** 4 words from the first 44 bits of the event id. The short
  id compared 32 bits.
- **Fingerprint phrase:** 8 words from the first 88 bits of the same
  fingerprint digest. The hex fingerprint compared 80 bits.
- **One derivation, in the node.** It lives in `node/` (`agatha_node.phrase`),
  not in `core/`: it is presentation, never in an event, and not projection.
  The CLI prints it and the API returns it (`phrase` on a draft summary;
  `context.fingerprint_phrase` on a passkey registration draft;
  `phrase` on a key request and on a key-request check; `fingerprint_phrase`
  and `phrase` on an inbox registration). The web has no copy: it shows what
  the node sent. No event format change.
- **Where:** the CLI prints `  words: …` under every `draft …` line, and
  `fingerprint: <words>  (<hex>)` for key requests. The web shows the words on
  Drafts to sign (card header and batch review), on the invitation page (the
  key request's fingerprint, and after an invited passkey, the fingerprint the
  admin's inbox item shows), on Registrations and in Add a server. The short id
  and the hex fingerprint move into a closed "Technical details" (on Drafts,
  the card's existing "Event details").
- **Drafts to sign** has two groups instead of five: "Sign here" (several with
  one prompt, an invitation, one prompt each) and "Sign on another device"
  (kept by the person's account, or signed at another address). The origin note
  is one sentence: "This page signs with your passkeys for <origin>."
- The `?draft=<short>` links and the short ids in result messages stay: they
  address a draft, they are not a comparison.

## Collision reasoning

The comparison defends against a substitute event (or key) that a local
process or a channel in the middle crafted to look the same. An attacker who
grinds candidates needs about 2^b tries for a given b-bit target (a second
preimage, not a birthday bound: the target is fixed by the genuine event).

| Comparison          | Before      | Now                    |
|---------------------|-------------|------------------------|
| Draft               | 32 bits hex | 44 bits, 4 words       |
| Key fingerprint     | 80 bits hex | 88 bits, 8 words       |

Both are stronger than before: 2^12 and 2^8 times more work. 44 bits is about
1.8 × 10^13 tries; producing each candidate means building a valid draft body
and hashing it, and the person must sign within minutes of the CLI printing the
words. The passkey assertion signs the full id, so a near match on screen
never yields a signature over a different event unless the person approves it.

## Alternatives considered

- **3 words (33 bits) for drafts.** Barely above today's 32; four words read as
  quickly and leave margin.
- **EFF large wordlist (7776 words, 12.9 bits each):** fewer words for the same
  bits, but longer words, a CC BY licence, and no independent test vectors.
- **PGP word list (256 + 256 words, 8 bits each):** more words for the same
  bits (6 for 44 bits, 10 for 80).
- **A TypeScript copy of the derivation:** not needed, the node computes every
  phrase the web shows; one implementation means nothing to keep in step.
- **Localized wordlists:** the same words must show in every locale and the
  CLI, which has no locale; English is the code's language (invariant 7) and
  the words are identifiers, not UI text.

## Consequences

- People compare words; the hex stays available, one click away, for anyone
  who wants to check it against an older printout.
- Changing the wordlist, the word counts or the bit order changes what every
  node prints: `node/tests/test_phrase.py` pins them with recorded vectors, and
  such a change needs a new decision.
- A node of an older version prints no words; a page served by a newer node
  shows its words, and the short id in Technical details still matches.
