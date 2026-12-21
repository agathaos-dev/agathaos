# agathaos-core

Package `agatha_core`: the production implementation of the agatha/v0 event
format and the only implementation of the state projection. Specification:
`docs/specs/01-core.md`. Built in phase 1.

| Module | Use |
| --- | --- |
| `canonical` | `canonical_bytes`, `canonical_json`, strict `parse_json` |
| `ids` | `compute_id`, `signed_message`, `webauthn_challenge`, `event_path` |
| `clock` | `next_clock` (the caller passes wall time) |
| `crypto` | `sign_ed25519`, `verify_ed25519`, `verify_webauthn_es256` |
| `catalog` | `CATALOG`: types, actor kinds, roles, enums, anchors |
| `models` | pydantic envelope and payload models |
| `validate` | `check_structure` → `Verdict(status, code, message)` |
| `order` | `order`, `CanonicalOrder` (incremental), `is_ancestor` |
| `store` | `SQLiteEventStore`, `PostgresEventStore`: append-only log with pending resolution; `append_many` in one transaction |
| `projection` | `project(events, until=None)` → `State`; projection tables |
| `metrics` | `compute(events, utc_offset_minutes=…)` → `Metrics`: dogfood counts per day, read from the State (decision 0057) |

```python
from agatha_core.store import SQLiteEventStore
from agatha_core.projection import project

store = SQLiteEventStore("node.db")
store.append(event_bytes)  # valid, pending or invalid; never dropped
store.append_many(events)  # the same, in one transaction
state = project(store.valid_events())
state.to_json()  # canonical JSON, same bytes on every node
```

Copyright (C) 2026 Luis Fuentes. Licensed under AGPL-3.0-only; see `LICENSE`.
