"""Benchmark of the background loop's idle round (docs/decisions/0186).

One node home with two logs on Postgres, each of about `--events` events and each
with its own git remote. After a few rounds bring everything in, it times rounds in
which nothing changed, and counts per round: git commands by subcommand (and the
network ones: `ls-remote`, `fetch`, `pull`, `push`), Postgres statements and those
that write, projection rebuilds and the process's RSS. Then it runs `--rounds`
more with ingestion on (planning and close gates run every round) and reports the
RSS after each, to see that memory stays steady.

    uv run python server/tests/bench_idle_round.py --events 1000
    # on a Postgres you started, instead of a throwaway cluster:
    uv run python server/tests/bench_idle_round.py --database-url postgresql://...

Targets: an idle round with two logs under 300 ms, at most one `ls-remote` per log,
no projection rebuild, no table write; RSS steady under 300 MB.

The loop is called as `agatha serve` calls it: `round_all` when this checkout has
it, else the steps the loop ran before it (to measure a checkout without it).
"""

from __future__ import annotations

import argparse
import os
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for path in (HERE, ROOT / "node" / "tests", ROOT / "core" / "tests"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from agatha_core.store import SQLiteEventStore  # noqa: E402
from agatha_node.config import Home  # noqa: E402
from agatha_node.team import join, node_key_draft  # noqa: E402
from nodekit import Team, bare_remote, seed_log  # noqa: E402

LOGS = ("tm_bench_a", "tm_bench_b")
NETWORK = ("ls-remote", "fetch", "pull", "push", "clone")
TARGET_MS = 300.0
TARGET_MB = 300.0
WRITES = ("INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "TRUNCATE")


def make_home(workdir: Path, events: int) -> Home:
    """A node home that joined two logs of about `events` events each."""
    home = Home(workdir / "home")
    config = home.init("n_bench")
    for log in LOGS:
        team = Team(log)
        seed = SQLiteEventStore(":memory:")
        team.create(seed)
        team.register_node(seed, node_key_draft(home, config, log, "p_luis"))
        initiative = team.initiative(seed, ["github.com/acme/api"])
        while len(seed.valid_events()) < events:
            team.task(seed, initiative, f"Task {len(seed.valid_events())}")
        remote = bare_remote(workdir / f"{log}.git")
        (workdir / log).mkdir()
        seed_log(remote, seed.valid_events(), workdir / log)
        joined, _ = join(home, remote, "p_luis")
        assert joined == log
    return home


class Counts:
    """What the code under measure does, counted by patching git, psycopg and the projection."""

    def __init__(self) -> None:
        self.git: Counter[str] = Counter()
        self.sql = 0
        self.writes: Counter[str] = Counter()
        self.rebuilds = 0
        self.projections = 0

    @contextmanager
    def watching(self) -> Iterator[None]:
        import agatha_node.gates as gates
        import agatha_node.team as team
        import psycopg

        real_run: Any = subprocess.run
        real_exec: Any = psycopg.Cursor.execute
        real_many: Any = psycopg.Cursor.executemany
        real_write: Any = getattr(team, "write_tables")  # noqa: B009
        real_project: Any = getattr(team, "project")  # noqa: B009

        def run(args: Any, *a: Any, **k: Any) -> Any:
            if isinstance(args, list) and args[:1] == ["git"]:
                sub = next((x for x in args[1:] if not x.startswith("-") and "=" not in x), "?")
                self.git[sub] += 1
            return real_run(args, *a, **k)

        def note(statement: Any) -> None:
            self.sql += 1
            text = str(statement if isinstance(statement, str) else statement.as_string(None))
            verb = text.lstrip().split(None, 1)[0].upper() if text.strip() else ""
            if verb in WRITES:
                self.writes[verb] += 1

        def execute(cursor: Any, statement: Any, *a: Any, **k: Any) -> Any:
            note(statement)
            return real_exec(cursor, statement, *a, **k)

        def executemany(cursor: Any, statement: Any, *a: Any, **k: Any) -> Any:
            note(statement)
            return real_many(cursor, statement, *a, **k)

        def write_tables(*a: Any, **k: Any) -> Any:
            self.rebuilds += 1
            return real_write(*a, **k)

        def project(*a: Any, **k: Any) -> Any:
            self.projections += 1
            return real_project(*a, **k)

        patched: list[tuple[Any, str, Any, Any]] = [
            (subprocess, "run", run, real_run),
            (psycopg.Cursor, "execute", execute, real_exec),
            (psycopg.Cursor, "executemany", executemany, real_many),
            (team, "write_tables", write_tables, real_write),
            (team, "project", project, real_project),
            (gates, "project", project, real_project),
        ]
        for target, name, replacement, _ in patched:
            setattr(target, name, replacement)
        try:
            yield
        finally:
            for target, name, _, original in patched:
                setattr(target, name, original)


def loop_round(home: Home) -> Callable[[bool], None]:
    """One round of `sync_loop` after `prepare` and ingestion."""
    from agatha_node import serve

    if hasattr(serve, "round_all"):
        planned: dict[str, Any] = {}
        return lambda ingested: None if serve.round_all(home, planned, ingested) else None

    from agatha_node import account

    def before(ingested: bool) -> None:  # the loop's steps before docs/decisions/0186
        serve.sync_all(home)
        account.sync_all(home)
        serve.plan_all(home)
        serve.close_all(home)

    return before


def rss_mb() -> float:
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True)
    return int(out.stdout.split()[0]) / 1024


def bench(home: Home, warm: int, idle: int, rounds: int) -> bool:
    from agatha_node import serve

    step = loop_round(home)
    for _ in range(warm):
        step(True)
    times: list[float] = []
    counts = Counts()
    with counts.watching():
        for _ in range(idle):
            start = time.perf_counter()
            step(False)
            times.append((time.perf_counter() - start) * 1000)
    per = float(idle)
    network = {k: counts.git[k] / per for k in NETWORK if counts.git[k]}
    median = statistics.median(times)
    print(f"idle round, {len(LOGS)} logs: median {median:.0f} ms, worst {max(times):.0f} ms")
    print(f"  git per round: {dict((k, v / per) for k, v in sorted(counts.git.items()))}")
    print(f"  network git per round: {network}")
    print(f"  SQL statements per round: {counts.sql / per:.1f}, writes: {dict(counts.writes)}")
    print(f"  projection rebuilds: {counts.rebuilds}, projections computed: {counts.projections}")
    ok = (
        median < TARGET_MS
        and counts.git["ls-remote"] <= len(LOGS) * idle
        and not any(counts.git[k] for k in NETWORK if k != "ls-remote")
        and counts.rebuilds == 0
        and counts.projections == 0
        and not counts.writes
    )

    samples = []
    for n in range(rounds):
        serve.ingest_all(home)
        step(True)
        samples.append(rss_mb())
        if n % 10 == 9:
            print(f"  after {n + 1} rounds with ingestion: RSS {samples[-1]:.0f} MB")
    grew = samples[-1] - samples[len(samples) // 3] if samples else 0.0
    print(f"RSS: {samples[0]:.0f} MB to {samples[-1]:.0f} MB, {grew:+.1f} MB over the last 2/3")
    ok = ok and (not samples or (max(samples) < TARGET_MB and grew < 10))
    print("targets met" if ok else "targets NOT met")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--events", type=int, default=500)
    parser.add_argument("--database-url")
    parser.add_argument("--warm", type=int, default=3)
    parser.add_argument("--idle", type=int, default=10)
    parser.add_argument("--rounds", type=int, default=30)
    args = parser.parse_args()
    from agatha_node.team import DATABASE_URL
    from pgkit import fresh_database, postgres_url

    with tempfile.TemporaryDirectory(prefix="agatha-bench-") as tmp:
        if args.database_url:
            os.environ[DATABASE_URL] = fresh_database(args.database_url)
            home = make_home(Path(tmp), args.events)
            return 0 if bench(home, args.warm, args.idle, args.rounds) else 1
        with postgres_url() as url:
            os.environ[DATABASE_URL] = fresh_database(url)
            home = make_home(Path(tmp), args.events)
            ok = bench(home, args.warm, args.idle, args.rounds)
            from agatha_node.team import STORES

            STORES.clear()
            return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
