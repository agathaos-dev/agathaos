# 0015. Who registers an encryption key: its person only, or also an admin

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:1d864eecccd061c42b07751f986a174b550415af84b9e160022de5c440fb9aba`,
  alternative 0 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 4 (Settings, decision 0066), writing the authority tests of
  `agatha_core.members`
- Pinned by: nothing new; the current projection behavior is unchanged

## Ambiguity

SPEC section 4 says an `encryption` key "is registered, like a node key, by an
event signed with its person's presence key". Section 9 ("Key registration")
names only two classes: a node key is registered only by its own person, never
by an admin (`role_missing`); a presence key by its person or an admin
(catalog roles `owner`, `admin`). The catalog gives `key.registered` the roles
`owner` and `admin` for every class.

The projection (`_on_key_registered`) refuses an admin only for `node` keys.
An admin's `key.registered` of another person's `encryption` key is valid
today (checked on 2026-10-23 with `spec/reference/log_builder.py`: p_example, an
admin, registers `k_ana_x25519` for p_ana, and `invalid_by_authority` is
empty). Such a key receives wrapped scope keys (section 3), so an admin could
name a machine that reads a reader's separable content on that reader's
behalf.

## Readings

1. **Owner only, like node keys** (the wording of section 4): an admin's
   registration of another person's encryption key is invalid
   (`role_missing`). Changes the projection and needs a vector.
2. **Owner or admin, like presence keys** (what core does): section 4 should
   then say "registered by its person or an admin".

Settings (decision 0066) offers no registration of node or encryption keys
from the web either way: they come from `agatha key register --node` or
`--encryption` on the node that holds them, signed by its person.

## Proposed SPEC wording (reading 1)

Section 9, "Key registration": "A node or encryption key is registered only by
its own person, never by an admin (`role_missing`)."

## Proposed vectors (reading 1)

`spec/vectors/projection/encryption_key_registration.json`: an admin's
`key.registered` of another person's encryption key is invalid by authority
(`role_missing`); the person's own is valid.
