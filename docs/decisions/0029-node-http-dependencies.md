# 0029. Node HTTP stack: FastAPI, uvicorn, httpx2; week-old releases

- Status: Accepted
- Date: 2026-10-22
- Source: phase 2 worker session (MVP run authorized by Luis Fuentes); listed in the phase 2 report for review

## Context

The node serves a localhost HTTP API (FastAPI, decision 0015) and calls the
GitHub REST API. Checked on PyPI on 2026-10-22:

- fastapi: 0.143.0 (2026-10-08); fourteen releases from 0.143.1 to 0.159.1
  between 2026-10-18 and 2026-10-21. Since 0.142 it requires
  `opentelemetry-api>=1.44.0`.
- starlette 1.8.0 (2026-10-13), 1.9.0 (2026-10-18). Its `TestClient` (1.8.0)
  imports `httpx2` first and warns that using `httpx` is deprecated.
- uvicorn 0.54.0 (2026-09-25).
- httpx 0.28.1 (2024-12-06, last stable; 1.0 only as dev releases);
  httpx2 2.13.1 (2026-09-23, pydantic/httpx2, BSD-3-Clause), 2.14+ newer than a week.
- truststore 0.10.5 (2026-10-12), required by httpx2.

The run's rule is to prefer releases at least a week old.

## Decision

`agathaos` depends on `fastapi>=0.143.0,<0.144`, `uvicorn>=0.54.0,<0.55` and
`httpx2>=2.13.1,<2.14` (GitHub client; also used by Starlette's TestClient in
tests). The workspace `pyproject.toml` sets uv's `exclude-newer-package` to
2026-10-14 for fastapi, starlette and truststore, so the lock resolves to
fastapi 0.143.0, starlette 1.8.0 and truststore 0.10.5 instead of releases a few
days old. `uv.lock` pins every version.

## Alternatives considered

- httpx 0.28.1: stable and widely used, but Starlette's TestClient now warns on
  it and the maintained line moved to httpx2.
- stdlib `urllib.request` for GitHub: no dependency, but no mock transport for
  fixtures and manual pagination/ETag handling; tests still need httpx2.
- A global `exclude-newer`: conflicts with dev tools pinned in phase 0 (ruff 0.17.1).

## Consequences

Upgrading fastapi or starlette past the cutoff means editing the cutoff and
relocking. FastAPI brings opentelemetry-api as a transitive dependency.
