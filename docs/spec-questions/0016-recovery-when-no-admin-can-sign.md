# 0016. Recovery when no admin can sign

- Status: Open in Agatha. Proposed to Luis on 2026-10-27 (phase 6 T10) as
  decision `sha256:694d08b2f7f1f1d48c42e062d8c5993cfbebe6d1cdac38e81badf5fb41983738`,
  alternative 0 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 4 (Settings, decision 0066; risk R2 in `docs/dogfood/risks.md`)
- Pinned by: `core/tests/test_members.py` (the warnings), nothing in the spec

## Ambiguity

Authority comes only from presence keys (CLAUDE.md, invariant 4). Persons,
keys and roles are changed only by an admin (catalog), and a key's person can
add their own keys only while they still hold a registered, unrevoked
passkey. SPEC section 9 counts only the first `team.created`, once
(`team_exists`). So when no person holding `admin` for the team keeps a
passkey that signs (lost, or revoked), nobody can ever add a person, register
a key or grant a role in that team again, and when no decider keeps one,
nobody signs the team's decisions. The log stays readable and agents keep
recording; nothing in the spec recovers authority.

Settings now warns before a revocation that would leave no admin or no
decider with a passkey (`no_admin_left`, `no_decider_left`) and before a
person's last passkey (`last_presence_key`), and a second passkey can be
added from the web, signed by the first. A lost device, not a revocation, is
not prevented by any warning.

## What a team does today if every admin passkey is lost

Found a new team (a new `team.created`, a new log repository) and recreate its
initiatives and tasks; the old log stays as read-only history. Nothing links
the two logs.

## Options for the spec

1. **Accept it.** Document that a team must keep two admins, or one admin with
   two passkeys on different devices; the Settings warnings and the dogfood
   runbook say so. No spec change.
2. **Recovery keys.** A presence key of class `recovery` (or a flag on a
   presence key), registered in advance and kept offline (a security key in a
   safe), that may sign only `key.registered` and `role.granted`. Needs a new
   key class or field, catalog roles and vectors.
3. **Quorum of persons.** A `key.registered` or `role.granted` is valid when
   signed by k of the team's n persons holding a stated role, even without
   admin. Needs multi-signature events: a larger format change.
4. **Successor team.** A `team.created` that names a predecessor team and its
   last event, so readers can follow history across the reset. Needs a field
   on `team.created` and reader conventions.

Option 1 is what the code and runbook do now; options 2 to 4 change the format
and need a person's decision first (CLAUDE.md, invariant 6).
