"""Benchmark of the hosted server for a signed-in person (docs/decisions/0182, 0184).

Seeds an organization log with three projects (like a small hosted server), signs a
person in with a software passkey (test-only, as in test_organization.py), leaves
50 of their drafts waiting in two of them, and times each request the web app
makes: the node info, the inbox, the drafts, the board, the organization, a task,
an initiative, members, gates, the sign options and a signature. It prints the
median and worst time of each, the Postgres statements of each, and the server's
memory at idle, during sync rounds and with an `agatha` CLI process beside it.

    # in this process, events on a Postgres you started (or SQLite without --database-url)
    uv run python server/tests/bench_signed_in.py --events 1000 \
        --database-url postgresql://agatha:bench@127.0.0.1:55432/agatha

    # Render's profile: the image in a container with 0.5 CPU and 512 MB, Postgres
    # with 0.1 CPU and 256 MB (builds the image; needs Docker)
    uv run python server/tests/bench_signed_in.py --events 1000 --docker

Targets: any signed-in route under 150 ms and sign options and a signature under
300 ms (medians), a whole page load under 1 s, steady memory under 350 MB, no
restart while a CLI command runs beside the server.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any, Protocol

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for path in (HERE, ROOT / "node" / "tests", ROOT / "core" / "tests"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from agatha_core.encoding import b64url_decode, b64url_encode  # noqa: E402
from agatha_core.store import SQLiteEventStore  # noqa: E402
from agatha_core.validate import Status  # noqa: E402
from nodekit import T0, Person, bare_remote, heads_of, seed_log  # noqa: E402

HOSTED = "https://app.example.com"
ORG, PROJECT = "org_bench", "tm_bench"
# The other projects of the organization (docs/decisions/0184): a person signed in to
# three projects, with drafts in each.
OTHERS = ("tm_bench_b", "tm_bench_c")
PROJECTS = (PROJECT, *OTHERS)
# Medians (docs/decisions/0184): any signed-in route under 150 ms, sign options
# and a signature under 300 ms.
TARGETS_MS = {"route": 150.0, "sign options": 300.0, "signature": 300.0}
TARGET_MB = 350.0


# -- the logs ----------------------------------------------------------------------


class Logs:
    """An organization log and one project log of about `events` events (test-only)."""

    def __init__(self) -> None:
        self.luis = Person("p_luis", origin=HOSTED)
        self.server = Person("p_server", origin=HOSTED)
        self.wall = T0
        self.initiative = ""
        self.stores = {log: SQLiteEventStore(":memory:") for log in (ORG, *PROJECTS)}
        self.initiatives: dict[str, str] = {}
        self.task = ""

    def submit(self, log: str, type_: str, data: dict[str, Any]) -> dict[str, Any]:
        store = self.stores[log]
        self.wall += 1000
        event = self.luis.sign(log, type_, data, heads_of(store), self.wall)
        result = store.append(event)
        assert result.status is Status.VALID, (type_, result)
        return event

    def genesis(self, log: str, type_: str, data: dict[str, Any]) -> None:
        self.wall += 1000
        initial = {"key": self.luis.key, "public_key": self.luis.public_key()}
        body = {"webauthn_origins": [HOSTED], "initial_key": initial, **data}
        event = self.luis.sign(log, type_, body, [], self.wall)
        assert self.stores[log].append(event).status is Status.VALID

    def add_server(self, log: str, scope: str) -> None:
        self.submit(log, "person.added", {"person": "p_server", "name": "Server"})
        self.submit(
            log,
            "key.registered",
            {
                "key": self.server.key,
                "key_class": "presence",
                "person": "p_server",
                "public_key": self.server.public_key(),
            },
        )
        self.submit(log, "role.granted", {"person": "p_server", "role": "observer", "scope": scope})

    def build(self, events: int) -> None:
        self.genesis(ORG, "organization.created", {"name": "Bench"})
        self.add_server(ORG, "organization")
        for project in PROJECTS:
            self.project(project, events if project == PROJECT else events // 10)
        self.initiative = self.initiatives[PROJECT]

    def project(self, project: str, events: int) -> None:
        created = self.submit(
            ORG,
            "project.created",
            {
                "project": project,
                "name": f"Bench {project}",
                "repos": ["github.com/bench/app"],
                "log": project,
            },
        )
        self.genesis(
            project,
            "team.created",
            {"name": f"Bench {project}", "organization": ORG, "project_event": created["id"]},
        )
        for role in ("decider", "dev"):
            self.submit(
                project, "role.granted", {"person": "p_luis", "role": role, "scope": "team"}
            )
        self.add_server(project, "team")
        self.initiatives[project] = initiative = self.submit(
            project,
            "initiative.created",
            {"title": "Bench initiative", "repos": ["github.com/bench/app"], "priority": 1},
        )["id"]
        n = 0
        while len(self.stores[project].canonical_ids()) < events:
            n += 1
            task = self.submit(
                project, "task.created", {"initiative": initiative, "title": f"Task {n}"}
            )
            if project == PROJECT and not self.task:
                self.task = task["id"]

    def counts(self) -> str:
        return ", ".join(f"{log} {len(s.canonical_ids())} events" for log, s in self.stores.items())

    def seed(self, root: Path) -> dict[str, str]:
        """A bare git remote per log, with its events pushed."""
        remotes = {}
        for log, store in self.stores.items():
            remotes[log] = bare_remote(root / f"{log}.git")
            (root / "seed" / log).mkdir(parents=True)
            seed_log(remotes[log], store.valid_events(), root / "seed" / log)
        return remotes


# -- a client of the server ----------------------------------------------------------


class Client(Protocol):
    def call(self, method: str, path: str, body: Any = None) -> tuple[int, Any]: ...


class HTTPClient:
    """The web app's requests over HTTP, keeping the session cookie by hand (it is
    Secure for an https origin, and the benchmark talks plain http to localhost)."""

    def __init__(self, base: str) -> None:
        self.base = base
        self.cookie: str | None = None

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("origin", HOSTED)
        if data is not None:
            request.add_header("content-type", "application/json")
        if self.cookie:
            request.add_header("cookie", self.cookie)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                status, raw, headers = response.status, response.read(), response.headers
        except urllib.error.HTTPError as exc:
            status, raw, headers = exc.code, exc.read(), exc.headers
        for value in headers.get_all("set-cookie") or []:
            self.cookie = value.split(";", 1)[0]
        return status, json.loads(raw) if raw else None


class TestClientAdapter:
    def __init__(self, client: Any) -> None:
        self.client = client

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        response = self.client.request(method, path, json=body)
        return response.status_code, response.json() if response.content else None


def assertion_body(person: Person, options: dict[str, Any]) -> dict[str, str]:
    challenge = b64url_decode(options["publicKey"]["challenge"])
    auth, client_data, sig = person.authenticator.assert_challenge(challenge)
    return {
        "credential_id": b64url_encode(person.credential),
        "client": b64url_encode(client_data),
        "authenticator": b64url_encode(auth),
        "signature": b64url_encode(sig),
    }


def expect(found: tuple[int, Any], *ok: int) -> Any:
    status, body = found
    if status not in ok:
        raise AssertionError(f"HTTP {status}: {body}")
    return body


def sign_in(client: Client, person: Person) -> None:
    options = expect(client.call("POST", "/api/login/options"), 200)
    expect(client.call("POST", "/api/login", assertion_body(person, options)), 200)


def link_sign_in(admin: Client, client: Client, person: str) -> None:
    """An account session with no passkey (`Login.key == ""`): an admin's sign-in link
    for `person` on a new device, redeemed by `client`."""
    found = expect(admin.call("POST", f"/api/t/{PROJECT}/sign-in-links", {"person": person}), 201)
    code = str(found["url"]).split("#e=", 1)[1]
    expect(client.call("POST", "/api/login/email/redeem", {"code": code}), 200)


def new_draft(client: Client, initiative: str, n: int, project: str = PROJECT) -> str:
    found = expect(
        client.call(
            "POST",
            f"/api/t/{project}/drafts",
            {"type": "task.created", "data": {"initiative": initiative, "title": f"Bench {n}"}},
        ),
        201,
    )
    return str(found["draft"]["id"])


def waiting_drafts(client: Client, logs: Logs, count: int) -> None:
    """`count` unsigned drafts of the signed-in person, spread over the other projects
    (a person signs a project's drafts in order: the measured signatures are in
    PROJECT)."""
    for n in range(count):
        project = OTHERS[n % len(OTHERS)]
        new_draft(client, logs.initiatives[project], 10_000 + n, project)


def signed_in_pages(client: Client, linked: Client, logs: Logs) -> dict[str, Callable[[], object]]:
    """The reads the web app makes for a signed-in person."""

    def get(path: str) -> Callable[[], object]:
        return lambda: expect(client.call("GET", path), 200)

    team = f"/api/t/{PROJECT}"
    return {
        "node info (/api)": get("/api"),
        "/api, link session": lambda: expect(linked.call("GET", "/api"), 200),
        "inbox": get(f"{team}/inbox/p_luis"),
        "drafts": get("/api/drafts"),
        "board": get(f"{team}/board"),
        "organization": get(f"/api/o/{ORG}/admin"),
        "projects (/api/o)": get(f"/api/o/{ORG}"),
        "task": get(f"{team}/tasks/{logs.task}"),
        "initiative": get(f"{team}/initiatives/{logs.initiative}"),
        "members": get(f"{team}/members"),
        "gates": get(f"{team}/gates"),
    }


# -- timings -------------------------------------------------------------------------


def timed(fn: Callable[[], object]) -> tuple[float, object]:
    started = time.perf_counter()
    result = fn()
    return (time.perf_counter() - started) * 1000, result


def measure(client: Client, linked: Client, logs: Logs, rounds: int) -> dict[str, list[float]]:
    """Each request of a signed-in person, `rounds` times: the pages one by one and
    all at once, then a signature; and the node info for a session opened by a
    sign-in link (`linked`, no passkey)."""
    pages = signed_in_pages(client, linked, logs)
    names = [*pages, "page load (parallel)", "sign options", "signature"]
    times: dict[str, list[float]] = {name: [] for name in names}

    def all_at_once() -> object:
        # The web app asks for these at once when a page opens.
        with ThreadPoolExecutor(len(pages)) as pool:
            return [f.result() for f in [pool.submit(fn) for fn in pages.values()]]

    for n in range(rounds):
        for name, fn in pages.items():
            times[name].append(timed(fn)[0])
        times["page load (parallel)"].append(timed(all_at_once)[0])
        draft = new_draft(client, logs.initiative, n)
        took, found = timed(
            partial(client.call, "POST", "/api/webauthn/sign/options", {"draft": draft})
        )
        times["sign options"].append(took)
        body = assertion_body(logs.luis, expect(found, 200))  # type: ignore[arg-type]
        took, found = timed(partial(client.call, "POST", f"/api/drafts/{draft}/signature", body))
        expect(found, 201, 202)  # type: ignore[arg-type]
        times["signature"].append(took)
    return times


class SQLCount:
    """Postgres connections opened and SQL statements sent while counting (in this
    process; nothing else runs then)."""

    def __init__(self) -> None:
        import psycopg

        self.connections = self.statements = 0
        self.on = False
        connect, execute = psycopg.connect, psycopg.Cursor.execute

        def counted_connect(*args: Any, **kwargs: Any) -> Any:
            self.connections += self.on
            return connect(*args, **kwargs)

        def counted_execute(cursor: Any, *args: Any, **kwargs: Any) -> Any:
            self.statements += self.on
            return execute(cursor, *args, **kwargs)

        psycopg.connect = counted_connect
        psycopg.Cursor.execute = counted_execute  # type: ignore[assignment, method-assign]

    def of(self, fn: Callable[[], object]) -> tuple[int, int]:
        self.connections = self.statements = 0
        self.on = True
        try:
            fn()
        finally:
            self.on = False
        return self.connections, self.statements


def round_trips(count: SQLCount, client: Client, linked: Client, logs: Logs) -> dict[str, int]:
    """Connections and statements of each request, the second time it is made."""
    draft = new_draft(client, logs.initiative, 1000)
    options = expect(client.call("POST", "/api/webauthn/sign/options", {"draft": draft}), 200)
    requests: dict[str, Callable[[], object]] = {
        **signed_in_pages(client, linked, logs),
        "sign options": lambda: expect(
            client.call("POST", "/api/webauthn/sign/options", {"draft": draft}), 200
        ),
        "signature": lambda: expect(
            client.call(
                "POST", f"/api/drafts/{draft}/signature", assertion_body(logs.luis, options)
            ),
            201,
            202,
        ),
    }
    lines = ["## Postgres round trips", f"{'request':<20}{'connections':>12}{'statements':>12}"]
    counted = {}
    for name, fn in requests.items():
        if name != "signature":
            fn()  # warm, as a person's second page
        connections, statements = count.of(fn)
        counted[name] = statements
        lines.append(f"{name:<20}{connections:>12}{statements:>12}")
    print("\n".join(lines), flush=True)
    return counted


def report(title: str, times: dict[str, list[float]]) -> list[str]:
    lines = [f"## {title}", f"{'request':<20}{'median ms':>12}{'max ms':>10}  target"]
    failed = []
    for name, values in times.items():
        target = TARGETS_MS.get(name, TARGETS_MS["route"])
        if name == "page load (parallel)":  # every read at once: the page's, not a route's
            target = 1000.0
        median, worst = statistics.median(values), max(values)
        ok = "ok" if median < target else "MISSED"
        if median >= target:
            failed.append(name)
        lines.append(f"{name:<20}{median:>12.0f}{worst:>10.0f}  < {target:.0f} {ok}")
    print("\n".join(lines), flush=True)
    return failed


# -- in this process -------------------------------------------------------------------


def rss_mb() -> float:
    out = subprocess.run(
        ["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True, check=True
    )
    return int(out.stdout.strip()) / 1024


def run_local(events: int, rounds: int, database_url: str | None, drafts: int) -> int:
    from agatha_node.config import Home
    from agatha_node.serve import sync_loop
    from agatha_node.team import join
    from agatha_server.main import create_server_app
    from fastapi.testclient import TestClient

    if database_url:
        os.environ["AGATHA_DATABASE_URL"] = database_url
        _drop_schemas(database_url)
    count = SQLCount() if database_url else None
    logs = Logs()
    logs.build(events)
    with tempfile.TemporaryDirectory() as tmp:
        remotes = logs.seed(Path(tmp))
        home = Home(Path(tmp) / "server")
        home.init("n_server")
        for log in (ORG, *PROJECTS):
            join(home, remotes[log], "p_server")
        config = home.load()
        config.hosted = HOSTED
        home.save(config)
        print(logs.counts())
        test_client = TestClient(create_server_app(home, None), base_url="https://testserver")
        test_client.headers["origin"] = HOSTED
        client = TestClientAdapter(test_client)
        sign_in(client, logs.luis)
        linked_client = TestClient(create_server_app(home, None), base_url="https://testserver")
        linked_client.headers["origin"] = HOSTED
        linked = TestClientAdapter(linked_client)
        link_sign_in(client, linked, "p_server")
        waiting_drafts(client, logs, drafts)
        print(f"memory after sign-in: {rss_mb():.0f} MB")
        if count is not None:
            round_trips(count, client, linked, logs)
        failed = report("idle", measure(client, linked, logs, rounds))
        stop = threading.Event()
        syncer = threading.Thread(
            target=sync_loop, kwargs={"home": home, "stop": stop, "interval": 0.5}, daemon=True
        )
        syncer.start()
        try:
            failed += report("during sync rounds", measure(client, linked, logs, rounds))
        finally:
            stop.set()
            syncer.join()
        print(f"memory after: {rss_mb():.0f} MB")
    return 1 if failed else 0


def _drop_schemas(url: str) -> None:
    import psycopg

    with psycopg.connect(url, autocommit=True) as conn:
        for schema in (ORG, *PROJECTS, "agatha_node"):
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')


# -- Render's profile in Docker ----------------------------------------------------------


def docker(*args: str, check: bool = True) -> str:
    result = subprocess.run(["docker", *args], capture_output=True, text=True, check=False)
    if check and result.returncode != 0:
        raise AssertionError(f"docker {' '.join(args)}: {result.stdout}\n{result.stderr}")
    return result.stdout.strip()


def container_mb(name: str) -> float:
    """The container's memory as its cgroup counts it, which is what the limit kills on."""
    raw = docker("exec", name, "cat", "/sys/fs/cgroup/memory.current")
    return int(raw) / 1024 / 1024


@contextmanager
def sampled(name: str) -> Iterator[list[float]]:
    """The container's memory every 0.2 s while the block runs."""
    samples: list[float] = []
    stop = threading.Event()

    def sample() -> None:
        while not stop.is_set():
            try:
                samples.append(container_mb(name))
            except AssertionError:
                pass
            stop.wait(0.2)

    thread = threading.Thread(target=sample, daemon=True)
    thread.start()
    try:
        yield samples
    finally:
        stop.set()
        thread.join()


def run_docker(events: int, rounds: int, image: str | None, sync_interval: int, drafts: int) -> int:
    tag = image or "agatha-server:bench"
    if image is None:
        print("building the image ...", flush=True)
        docker("build", "-f", str(ROOT / "server" / "Dockerfile"), "--target", "runtime",
               "-t", tag, str(ROOT))  # fmt: skip
    logs = Logs()
    logs.build(events)
    suffix = secrets.token_hex(3)
    net, db, server = (
        f"agatha-bench-{suffix}",
        f"agatha-bench-db-{suffix}",
        f"agatha-bench-{suffix}",
    )
    password = secrets.token_urlsafe(16)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        logs.seed(root)
        subprocess.run(["chmod", "-R", "a+rwX", str(root)], check=True)
        (root / "gitconfig").write_text("[safe]\n\tdirectory = *\n")
        (root / "db_password").write_text(password)
        for f in ("gitconfig", "db_password"):
            (root / f).chmod(0o644)
        try:
            docker("network", "create", net)
            docker("run", "-d", "--name", db, "--network", net, "--cpus", "0.1",
                   "--memory", "256m", "-e", "POSTGRES_USER=agatha", "-e", "POSTGRES_DB=agatha",
                   "-e", f"POSTGRES_PASSWORD={password}", "postgres:17.6-bookworm")  # fmt: skip
            deadline = time.monotonic() + 120
            while (
                docker("exec", db, "pg_isready", "-U", "agatha", check=False).find("accepting") < 0
            ):
                if time.monotonic() > deadline:
                    raise AssertionError("Postgres did not start")
                time.sleep(1)
            time.sleep(2)  # the entrypoint restarts Postgres once after initdb
            docker("run", "-d", "--name", server, "--network", net, "--cpus", "0.5",
                   "--memory", "512m", "--memory-swap", "512m", "-p", "127.0.0.1::7340",
                   "-v", f"{root}:/bench",
                   "-e", f"AGATHA_ORIGIN={HOSTED}",
                   "-e", f"AGATHA_LOG_REMOTE=/bench/{PROJECT}.git",
                   "-e", "AGATHA_LOG_REMOTES="
                   + ",".join(f"/bench/{log}.git" for log in (ORG, *OTHERS)),
                   "-e", "AGATHA_PERSON=p_server", "-e", "AGATHA_NODE=n_bench_server",
                   "-e", f"AGATHA_DATABASE_URL=postgresql://agatha@{db}:5432/agatha",
                   "-e", "AGATHA_DATABASE_PASSWORD_FILE=/bench/db_password",
                   "-e", "GIT_CONFIG_GLOBAL=/bench/gitconfig",
                   "-e", f"AGATHA_SYNC_INTERVAL={sync_interval}",
                   tag)  # fmt: skip
            port = docker("port", server, "7340").splitlines()[0].rsplit(":", 1)[1]
            base = f"http://127.0.0.1:{port}"
            client = HTTPClient(base)
            deadline = time.monotonic() + 180
            while True:  # the server has joined both logs once the person can sign in
                try:
                    sign_in(client, logs.luis)
                    break
                except (AssertionError, OSError):
                    if time.monotonic() > deadline:
                        print(docker("logs", server, check=False))
                        raise
                    time.sleep(2)
            linked = HTTPClient(base)
            link_sign_in(client, linked, "p_server")
            waiting_drafts(client, logs, drafts)
            print(logs.counts())
            time.sleep(sync_interval * 2)
            with sampled(server) as idle:
                time.sleep(max(5, sync_interval * 2))
            print(f"memory idle (sync rounds every {sync_interval} s): "
                  f"median {statistics.median(idle):.0f} MB, max {max(idle):.0f} MB")  # fmt: skip
            with sampled(server) as busy:
                times = measure(client, linked, logs, rounds)
                failed = report("signed in, 0.5 CPU / 512 MB", times)
            print(f"memory during requests: max {max(busy):.0f} MB")
            restarts_before = docker("inspect", "-f", "{{.RestartCount}}", server)
            with sampled(server) as cli:
                out = subprocess.run(
                    ["docker", "exec", server, "agatha-server", "agatha", "verify",
                     "--project", PROJECT],  # fmt: skip
                    capture_output=True, text=True, check=False,
                )  # fmt: skip
                failed += report("with an agatha CLI beside it", measure(client, linked, logs, 2))
            state = json.loads(docker("inspect", "-f", "{{json .State}}", server))
            restarts = docker("inspect", "-f", "{{.RestartCount}}", server)
            print(
                f"memory with a CLI process: max {max(cli):.0f} MB; CLI exit {out.returncode}; "
                f"OOM killed {state['OOMKilled']}, running {state['Running']}, "
                f"restarts {restarts_before}->{restarts}"
            )
            steady = statistics.median(idle)
            if steady >= TARGET_MB or state["OOMKilled"] or not state["Running"]:
                failed.append("memory")
            logs_out = subprocess.run(
                ["docker", "logs", server], capture_output=True, text=True, check=False
            )
            sync_lines = [
                line
                for line in (logs_out.stdout + logs_out.stderr).splitlines()
                if "sync round" in line
            ]
            print("\n".join(["server log, last sync rounds:", *sync_lines[-3:]]))
        finally:
            for name in (server, db):
                docker("rm", "-f", name, check=False)
            docker("network", "rm", net, check=False)
    print("targets met" if not failed else f"targets missed: {', '.join(failed)}")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--events", type=int, default=1000, help="events in the project log")
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--database-url", help="Postgres for the in-process run")
    parser.add_argument("--docker", action="store_true", help="Render's profile in containers")
    parser.add_argument("--image", help="an image already built (skips the build)")
    parser.add_argument("--sync-interval", type=int, default=5)
    parser.add_argument("--drafts", type=int, default=50, help="drafts waiting to be signed")
    args = parser.parse_args()
    if args.docker:
        return run_docker(args.events, args.rounds, args.image, args.sync_interval, args.drafts)
    return run_local(args.events, args.rounds, args.database_url, args.drafts)


if __name__ == "__main__":
    sys.exit(main())
