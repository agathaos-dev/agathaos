"""Benchmark of the core store and projection (docs/decisions/0185).

Builds logs with `biglog.big_log` and times, for each size: appending every event
to a store, `project()`, `write_tables` (the first write and the refresh after one
more event), opening the store again (its reload), and `append_many` of every
event into an empty store where the core has it. On SQLite by default; with
`--database-url`, on Postgres (each size in a schema of its own, dropped after).

    uv run python core/tests/bench_core.py --sizes 1000 10000 30000
    uv run python core/tests/bench_core.py --database-url postgresql://127.0.0.1:55432/agatha

Targets (the task's brief): appending 10k events under 2 s in total; `project()`
plus a `write_tables` refresh at 10k under 100 ms.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from agatha_core.projection import project  # noqa: E402
from agatha_core.sqldb import Database, PostgresDatabase, write_tables  # noqa: E402
from agatha_core.store import LogStore, PostgresEventStore, SQLiteEventStore  # noqa: E402
from agatha_core.validate import Status  # noqa: E402
from biglog import big_log  # noqa: E402


@contextmanager
def opened(
    url: str | None,
) -> Iterator[Callable[[], tuple[LogStore, Database | sqlite3.Connection]]]:
    """A function opening the same store again, each time with its tables' database."""
    if url is None:
        with_path = Path(tempfile.gettempdir()) / f"agatha-bench-{uuid.uuid4().hex}.sqlite"
        stores: list[LogStore] = []

        def open_sqlite() -> tuple[LogStore, Database | sqlite3.Connection]:
            store = SQLiteEventStore(str(with_path))
            stores.append(store)
            return store, store.conn

        try:
            yield open_sqlite
        finally:
            for store in stores:
                store.close()
            with_path.unlink(missing_ok=True)
        return
    schema = "bench_" + uuid.uuid4().hex[:12]
    pg_stores: list[PostgresEventStore] = []

    def open_postgres() -> tuple[LogStore, Database | sqlite3.Connection]:
        store = PostgresEventStore(url, schema)
        pg_stores.append(store)
        return store, PostgresDatabase(store.conn)

    try:
        yield open_postgres
    finally:
        if pg_stores:
            pg_stores[-1].conn.execute(f"DROP SCHEMA {schema} CASCADE")
        for pg in pg_stores:
            pg.close()


def ms(seconds: float) -> str:
    return f"{seconds * 1000:9.1f} ms"


def run(size: int, url: str | None) -> dict[str, float]:
    events = big_log(size)
    head, last = events[:-1], events[-1]
    out: dict[str, float] = {}
    with opened(url) as reopen:
        store, db = reopen()
        start = time.perf_counter()
        for event in head:
            result = store.append(event)
            assert result.status is Status.VALID, result
        out["append"] = time.perf_counter() - start

        start = time.perf_counter()
        state = project(store.valid_events())
        out["project"] = time.perf_counter() - start

        start = time.perf_counter()
        write_tables(db, state)
        out["write_tables first"] = time.perf_counter() - start

        assert store.append(last).status is Status.VALID
        start = time.perf_counter()
        state = project(store.valid_events())
        out["project +1"] = time.perf_counter() - start
        start = time.perf_counter()
        write_tables(db, state)
        out["write_tables +1"] = time.perf_counter() - start

        start = time.perf_counter()
        reopen()
        out["reload"] = time.perf_counter() - start
    if hasattr(LogStore, "append_many"):  # not in the core before decision 0185
        with opened(url) as reopen:
            store, _ = reopen()
            start = time.perf_counter()
            results = store.append_many(events)
            out["append_many"] = time.perf_counter() - start
            assert all(r.status is Status.VALID for r in results)
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--sizes", type=int, nargs="+", default=[1000, 10000, 30000])
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args(argv)
    backend = "Postgres" if args.database_url else "SQLite"
    for size in args.sizes:
        results: dict[str, Any] = run(size, args.database_url)
        print(f"{backend}, {size} events")
        for name, seconds in results.items():
            print(f"  {name:20} {ms(seconds)}")
        refresh = results["project +1"] + results["write_tables +1"]
        print(f"  {'project + write +1':20} {ms(refresh)}")
        print(f"  {'append per event':20} {ms(results['append'] / size)}")


if __name__ == "__main__":
    main()
