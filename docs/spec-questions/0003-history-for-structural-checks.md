# 0003. Which keys and origins the structural check sees, and checks beyond the reference

- Status: Resolved by the maintainer on 2026-10-22: adopted, including the stricter step 3 checks and the three vectors.
- Found in: phase 1 (validate, store)
- Pinned by: `core/tests/test_validate.py`, `core/tests/test_store.py`

## Ambiguity

SPEC section 8 step 4 says "key registered" and section 3 says the origin MUST be
in "the team's `webauthn_origins`", but not registered or declared where: in the
whole local log, or in the event's causal history. With the whole local log, the
verdict depends on arrival order: an event whose key registration arrives later
would be `invalid` on one node and `valid` on another. Step 4 also comes before
step 5 (parents known), so an event received before its parents could be
rejected for an unknown key that is registered in the missing ancestry.

The reference also accepts events that break rules stated elsewhere in the spec:
`parents` unsorted, `tool` outside the catalog, enum values outside the catalog,
`repo` with a scheme or upper case, unknown top-level fields, malformed public
keys.

## Implemented (conservative) reading

- Keys and `webauthn_origins` are taken from `team.created` and `key.registered`
  events in the event's causal history (`team.created` also from itself).
- While parents are missing, only the self-contained checks run (steps 1 to 3,
  payload models, scheme); if they pass, the event is `pending`. Key, origin and
  signature are checked once all parents are known. The final verdict is the
  same for every arrival order.
- After the step 3 presence checks, these are invalid (`envelope_invalid`,
  `parents_not_sorted`, `data_invalid`): unknown top-level fields, wrong envelope
  types, negative clock values, parents not sorted or repeated, payload values
  of the wrong type, enum values not in the catalog, anchors without their
  catalog fields, `repo` not in section 7 form, `tool` not in the catalog or
  `other:<name>`, `scope` not `team` or an event id, public keys of the wrong
  length for their class. Strict JSON parsing rejects duplicate keys and lone
  surrogates.
- Messages for the reference's reasons are the reference's text; every verdict
  also carries a stable code (`agatha_core.validate.Reason`).

## Proposed SPEC wording (section 8, step 4)

> Keys and origins are those registered in the event's causal history (and, for
> `team.created`, by the event itself). An event whose parents are not all known
> is pending; steps 4 and 6 are evaluated when they are.

And, in step 3: "data fields have the types and enum values of the catalog;
anchors carry their catalog fields; `parents` is sorted and has no repeats."

## Proposed vectors

`structural.json`: an event signed with a key registered by a concurrent (not
ancestor) `key.registered` → invalid `unknown key`; an event with a missing
parent and an unknown key → pending; unsorted parents → invalid.

## Resolution

Resolved by the maintainer on 2026-10-22: adopt, including the stricter step 3
checks. SPEC section 8 lists them in step 3, takes keys and origins from the
event's causal history and makes an event with missing parents pending before
the key check. SPEC section 3 adds unique object keys and no lone surrogates.
`spec/reference/agatha_ref.py` now reads keys from known ancestors, checks that
`parents` is sorted and distinct, and waits for parents before the key check.
New `spec/vectors/structural.json` scenarios: `key_registered_concurrently`
(and its control `key_registered_in_history`), `missing_parent_unknown_key_pending`
(and `unknown_key`), `parents_not_sorted`. Core already behaved this way
(decision 0040).
