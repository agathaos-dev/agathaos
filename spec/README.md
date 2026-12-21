# agatha/v0 spec

- `SPEC.md` — normative specification.
- `schemas/catalog.json` — event types, actor kinds, roles, required fields, enums, anchors.
- `reference/agatha_ref.py` — reference implementation (canonical form, id, ed25519, clock, structural check, order).
- `reference/gen_vectors.py` — regenerates `vectors/` (deterministic).
- `vectors/` — conformance vectors.
- `tests/test_vectors.py` — checks the reference against the vectors, and canonicalization against an independent RFC 8785 implementation.

```
uv pip install cryptography rfc8785 pytest   # or pip
python reference/gen_vectors.py
pytest tests -q
```

License: MIT.
