# 0187. Baseline modules at the depth that names a domain

- Status: Accepted
- Date: 2026-11-03
- Source: Agatha task "Baseline: modules at the depth that names a domain, so
  candidate rules are worth signing" (`sha256:86d303b7…`), session
  `sha256:bf227b52…`. Amends record 0136 (modules) and 0138 (candidate rules).

## Context

- **A pilot's backend was one module.** `agatha baseline` on a pilot's
  repository, a Django modular monolith (`src/<package>/<domain>/` with
  domains such as commerce, mechanics, pim, users and communications, plus
  three TypeScript front ends, `tests/` and `scripts/`), gave 8 modules:
  `.`, `.claude`, the three front ends, `scripts`, `src` and `tests`. The
  1182 backend files were the single module `src`.
- **So the candidate rules were trivial**: layers `src`, `tests`, `scripts`,
  and two `must_not_depend` against `tests` and `src`. The rules a team
  wants, such as "commerce does not import mechanics' models", could not be
  proposed, although the file cycles the summary listed already sat inside
  those domains.
- **Record 0136 left a depth option out** "until a pilot needs it". One does.

## Decision

- **Descend through wrapper directories.** Modules are still the first
  directories below the directories every indexed file shares, but a
  directory among them that is a wrapper is not a module: its modules are
  taken below it. A wrapper is
  - a directory whose indexed files all sit in one subdirectory (`src/`
    holding only `src/<package>/`): the chain of single subdirectories is
    followed, and the directory at its end is split; or
  - a package root (a directory whose parent is no Python package) whose own
    files are only `__init__.py`, with subpackages.

  A split directory's own files form the module named after it (`src/app`
  for `src/app/__init__.py` and `settings.py`), as the shared directory's did.
  The subdirectories of a split directory are checked the same way, so a
  domain whose parent is a package is never descended into: `commerce/models/`
  stays inside `commerce`.
- **Explicit roots.** `.agatha/baseline.toml`, committed in the repository,
  may list `module_roots`, directory globs read as rule globs are
  (`src/*/*`, `admin_front/src/features/*`). A matching directory is a module
  (the outermost, when two match), every directory above one is split, and
  the rest follows the automatic rule. The file is read at the summarized
  commit (`git show <commit>:.agatha/baseline.toml`), so the summary still
  depends only on the commit. An invalid file fails the command. The summary
  records the `module_roots` it used.
- **Globs stay disjoint.** Only split directories have modules below them,
  and they hold only their own files, so module globs never overlap: `m/**`
  for a module, `m/*` for a split directory's own files (record 0136). A
  scanner test (`deeper_module_globs`) and a Python one pin the deeper globs,
  and a test runs the candidate rules of the fixture through `agatha-scan
  eval` as gates do: none breaks on the clean commit, and the overlay where
  `users` imports `commerce` breaks exactly the layers rule and `users must
  not depend on commerce`.
- **Readable with more modules.**
  - The modules (JSON and the Markdown table) are sorted by files, largest
    first, then by name.
  - `--top` (default 10) also limits the candidate rules: the layers rule
    first, then the `must_not_depend` of the heaviest dependencies. The
    summary records `top`, so `agatha_repo_summary` gives the same rules.
  - Module cycles are listed before file cycles (they already were; a test
    pins it).
- **The layers rule leaves out the modules of a module cycle** instead of
  being dropped whenever a cycle exists, and it is proposed only when a
  reference goes between two of the modules it keeps. With domains, one cycle
  between two of them would otherwise remove the only rule that orders the
  rest. Leaving modules out keeps the rule true: a `layers` rule constrains
  only references between ends it matches. The rationale names the modules
  left out.
- **No event-format change.** The summary is a node file (format 1, two
  added fields), not an event.

## Amendment: Django project packages (2026-11-03)

Run on the pilot's repository, the first version of this record still gave
`src/<package>` (1181 files) as one module. The real shape is the usual
Django one: `src/__init__.py`, and `src/<package>/` with `__init__.py`,
`asgi.py`, `urls.py`, `wsgi.py` and about 23 app subpackages. It failed twice:
`src` was no wrapper (it has its own `__init__.py`), and `src/<package>` was
no package root (its parent is a package, and it has files besides
`__init__.py`). Amended:

- **An `__init__.py` alone does not stop a chain.** A directory whose own
  files are at most package markers and that has one subdirectory is passed
  through; its `__init__.py` forms the module named after it (`src`, glob
  `src/*`).
- **A package whose subpackages hold its code is split**, even with a few
  files of its own: two or more subpackages (directories with `__init__.py`)
  holding at least 90 % of its indexed files. Its own files (settings, urls,
  asgi, wsgi) form its module. "Package root" no longer means "its parent is
  no package": the rule is that **no package above it was split already**,
  which still keeps `commerce/models/` inside `commerce`.
- **Why 90 % and two subpackages.** A Django project package holds a handful
  of glue files beside its apps: 4 or 5 of 50 files in a small project, far
  fewer in the pilot's (4 of about 1181). 90 % splits those and keeps a
  package with substantial code of its own (a library with a `utils/`
  subpackage) one module; a single subpackage is the chain rule's case. The
  constant is `CONCENTRATION` in `agatha_node/baseline.py`, and
  `module_roots` remains the way out when it guesses wrong.
- **Fixture.** `scanner/tests/fixtures/django` has exactly that shape
  (`src/__init__.py`, `src/app/{__init__,asgi,urls,wsgi}.py`, apps `users`,
  `catalog` and `commerce`, with `commerce/models/` and `commerce/services/`);
  the modules are `src`, `src/app`, the three apps and `tests`. Unit tests
  pin the 90 % threshold, the two subpackages and the app's own subpackages.
- **agathaOS** gives the same 12 modules and 7 candidate rules as after the
  first version (none of its directories is a package with `__init__.py`
  above its apps).

## Alternatives considered

- **A fixed depth option (`--depth 3`).** One number does not fit a repository
  with `src/<package>/<domain>` beside `admin_front/src/features/<feature>`.
- **Always descend into a directory with a single child, and stop there.**
  Gives `src/<package>` as the module, still the whole backend.
- **Treat every directory with only `__init__.py` and subpackages as a
  wrapper.** Descends into a domain's own subpackages (`commerce/models/`,
  `commerce/views/`), too deep for rules between domains. Limiting it to the
  package root avoids that.
- **Explicit roots in the CLI (`--module-root`).** Not committed, so two runs
  by two people could summarize the same commit differently, and agents
  could not see why.
- **Explicit roots in `.agatha/repo.toml`.** That file links a checkout to a
  team and is written by `agatha repo link`; the module layout belongs to the
  code, whoever runs the baseline.
- **(Amendment) Split any package with two or more subpackages.** Splits a
  library whose code is mostly its own files beside a small `utils/` package.
- **(Amendment) A list of Django glue file names** (`settings.py`, `urls.py`,
  `asgi.py`, `wsgi.py`). Framework-specific, and misses `celery.py`,
  `routers.py` and the like; the share of files covers them all.
- **Keep dropping the layers rule on a module cycle.** On the pilot's shape
  the summary would then propose no layers rule at all.

## Consequences

- **On the fixture** (`scanner/tests/fixtures/domains`), the modules are the
  domains, `tests`, `scripts`, `src/app` and the front end's directories; the
  candidate rules include `must_not_depend` between domains and a layers rule
  over the domains outside the `mechanics` ↔ `communications` cycle. With
  `module_roots = ["front/src/features/*"]` each feature is a module.
- **On agathaOS** the code modules (`core`, `node`, `server`, `web`,
  `integrations`, `spec`, `tests`) and the seven candidate rules are the same.
  Only `.github` and `scanner`, whose files sit in chains of single
  directories, now end lower: `.github/cla` and the scanner's fixture
  repositories. Before and after are in `docs/dogfood/baseline.md`.
- A summary written before this change still reads (format 1); its candidate
  rules are limited to 10.
