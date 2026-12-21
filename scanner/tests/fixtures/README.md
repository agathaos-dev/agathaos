# Scanner fixtures

Two small repositories, one Python and one TypeScript, with the same design: a
shop with layers, a database reached through a repository, and two modules that
must stay apart. `agatha-scan index` tests use them (`tests/index.rs`), and so
do the graph and rule tests (`tests/rules.rs`): each rule kind has a clean
state and a state that violates it.

The tests copy a fixture into a temporary directory and commit it there with
fixed author, committer and dates, so the commit id is the same on every
machine. Nothing here is a git repository, and no third-party package is
imported: the index depends only on these files and the pinned indexers.

## Layout

```
python/
  repo/          clean state (the base commit)
  violations/    one overlay per rule kind (the head commit)
  rules.json     the three structural rules the overlays break, by version
typescript/
  repo/
  violations/
  rules.json
```

To build a head commit, copy `repo/`, then copy one `violations/<kind>/` over it
(same relative paths, files replaced), and commit. Applied to the clean state,
each overlay breaks exactly its own rule and keeps the other two.

## Files and what each is for

Python modules live under `shop/`, TypeScript modules under `src/`. The roles
are the same in both.

| Module | Role |
| --- | --- |
| `api/orders` | Top layer. Calls `services/ordering`. |
| `services/ordering` | Middle layer. Uses `domain/order` and `repo/orders`. |
| `domain/order` | Bottom layer. The `Order` entity; references nothing else. |
| `repo/orders` | The only module that may use `db` (`only_via`). |
| `db/connection` | The database: `connect()`. |
| `payments/charge` | Uses `domain/order`; must not depend on `inventory`. |
| `inventory/stock` | `reserve()`; `payments` must not depend on it. |
| `__init__.py` (Python) | Empty package markers. |
| `package.json`, `tsconfig.json` (TypeScript) | Package name and version for symbols; the project scip-typescript indexes. |

## Rules (`rules.json`) and the overlays that break them

`rules.json` maps a rule version to its rule, as `agatha-scan eval --rules`
reads it; the versions are placeholders (`sha256:00...01` to `...03`).

| Rule | Clean state | Overlay that violates it |
| --- | --- | --- |
| `must_not_depend` `payments/**` -> `inventory/**` | `payments/charge` references only `domain/order` | `violations/must_not_depend`: `payments/charge` imports and calls `inventory/stock.reserve` |
| `only_via` `**` -> `db/**` via `repo/**` | only `repo/orders` references `db/connection` | `violations/only_via`: `services/ordering` imports and calls `db/connection.connect` |
| `layers` `api`, `services`, `domain` | every reference goes down (or into modules outside the layers) | `violations/layers`: `domain/order` imports and calls `api/orders` |

Modules outside the three layers (`repo`, `db`, `payments`, `inventory`) are not
constrained by `layers`. A module's references to itself are not edges of the
file graph, so `db/connection` does not break `only_via`.

## `domains/`: a modular monolith for `agatha baseline` (decision 0187)

Not used by the scanner's own tests. `node/tests/test_baseline.py` summarizes
its graph (`node/tests/fixtures/scanner/graph-domains.json`):

- `repo/src/app/<domain>/`: `users` at the bottom, `catalog` on it, `commerce`
  on both; `mechanics` and `communications` import each other (a module
  cycle). `src/` holds only `src/app/`, a wrapper, so the domains are the
  modules. Imports inside the package are relative.
- `repo/tests/`, `repo/scripts/`: import the package as `src.app`.
- `repo/front/`: a TypeScript front end with `src/features/{cart,profile}`
  on `src/lib`, and `src/main.ts` on the features; a `module_roots` of
  `front/src/features/*` makes each feature a module.
- `violations/src/app/users/models.py`: `users` imports `commerce`, breaking
  the candidate layers rule and `users must not depend on commerce`.

## `django/`: a Django project package (decision 0187, amendment)

Not used by the scanner's own tests. `src/__init__.py`, and `src/app/` with
`__init__.py`, `asgi.py`, `urls.py`, `wsgi.py` beside the apps `users`,
`catalog` and `commerce` (with its own `models/` and `services/`
subpackages); `tests/`. Imports are absolute (`src.app...`). Its graph is
`node/tests/fixtures/scanner/graph-django.json`; the modules are the apps.
