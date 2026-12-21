"""Ingestion from git, recorded GitHub fixtures and deploys (phase 2 acceptance)."""

import json
import threading
import time
from collections.abc import Callable, MutableMapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from agatha_core.validate import Status
from agatha_node import github, serve
from agatha_node.api import summary as api_summary
from agatha_node.cli import main
from agatha_node.config import ConfigError, Home
from agatha_node.ingest import Ingestor, IngestReport
from agatha_node.repos import read_link
from agatha_node.team import TeamNode
from nodekit import FIXTURES, Cassette, Fleet, RunsListing, found_team, git

API, WEB = "github.com/acme/api", "github.com/acme/web"
API_MERGE = "886cd358d9bdf3848bdcf505a803911b52f7f92f"  # PR #12 merge_commit_sha
WEB_MERGE = "c49ff363b1d388c0c70b487f3e65ad02abdced7c"  # PR #7 merge_commit_sha


def start_session(node: TeamNode, task: str, tool: str = "claude-code") -> str:
    event, result = node.emitter.emit(
        "session.started", node.emitter.agent_actor(tool), {"task": task, "trace_level": 2}
    )
    assert result.status is Status.VALID
    return str(event["id"])


def code_repo(root: Path, name: str, origin: str) -> Path:
    path = root / name
    path.mkdir(parents=True)
    git(path, "init", "-q", "--initial-branch=main")
    git(path, "remote", "add", "origin", origin)
    commit(path, "Initial commit")
    return path


def commit(path: Path, message: str) -> str:
    git(path, "commit", "-q", "--allow-empty", "-m", message)
    return git(path, "rev-parse", "HEAD")


def run(capsys: pytest.CaptureFixture[str], home: Path, *argv: str) -> tuple[int, str]:
    code = main(["--home", str(home), *argv])
    captured = capsys.readouterr()
    return code, captured.out + captured.err


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path)


@pytest.fixture
def linked(fleet: Fleet, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, Path]:
    """acme/api and acme/web cloned and linked on node n_luis_mac."""
    repos = {
        API: code_repo(tmp_path / "src", "api", "git@github.com:acme/api.git"),
        WEB: code_repo(tmp_path / "src", "web", "https://github.com/Acme/Web.git"),
    }
    for path in repos.values():
        code, _ = run(capsys, fleet.homes["n_luis_mac"].root, "repo", "link", "--path", str(path))
        assert code == 0
    return repos


def use(monkeypatch: pytest.MonkeyPatch, cassette: Cassette | RunsListing) -> None:
    monkeypatch.setattr(github, "make_client", cassette.client)


def task_doc(fleet: Fleet, node: str = "n_luis_mac") -> dict[str, Any]:
    with fleet.node(node) as n:
        doc: dict[str, Any] = n.state().doc["tasks"][fleet.task]
    return doc


def test_prs_merged_in_two_repos_close_the_task(
    fleet: Fleet,
    linked: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home = fleet.homes["n_luis_mac"].root
    with fleet.node("n_luis_mac") as node:
        session = start_session(node, fleet.task)
    values = {"session": session}

    use(monkeypatch, Cassette("two_repos_before.json", values))
    code, output = run(capsys, home, "ingest", "git")
    assert code == 0, output
    assert "2 commit" in output and "3 pr_opened" in output and "1 pr_merged" in output
    task = task_doc(fleet)
    assert task["state"] == "in_review"
    assert [(pr["repo"], pr["number"], pr["state"]) for pr in task["prs"]] == [
        (API, 12, "merged"),
        (WEB, 7, "open"),
    ]

    after = Cassette("two_repos_after.json", values)
    use(monkeypatch, after)
    code, output = run(capsys, home, "ingest", "git")
    assert code == 0, output
    assert "emitted 1 pr_merged" in output
    task = task_doc(fleet)
    assert task["state"] == "done"
    assert {pr["merge_commit"] for pr in task["prs"]} == {API_MERGE, WEB_MERGE}
    # The unchanged api listing was answered with 304 to a conditional request.
    api_pulls = [r for r in after.requests if r.url.path == "/repos/acme/api/pulls"]
    assert api_pulls and api_pulls[0].headers["if-none-match"] == 'W/"api-pulls-1"'
    assert all(r.headers["x-github-api-version"] == "2022-11-28" for r in after.requests)

    # The other node sees the same closure after syncing.
    with fleet.node("n_luis_mac") as a, fleet.node("n_ana_mac") as b:
        a.sync()
        b.sync()
        assert b.state().doc["tasks"][fleet.task]["state"] == "done"
        assert a.state().to_json() == b.state().to_json()
        assert a.state().doc["invalid_by_authority"] == []


def test_running_ingestion_twice_emits_no_duplicates(
    fleet: Fleet,
    linked: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home = fleet.homes["n_luis_mac"].root
    with fleet.node("n_luis_mac") as node:
        values = {"session": start_session(node, fleet.task)}
    for name in ("two_repos_before.json", "two_repos_after.json"):
        use(monkeypatch, Cassette(name, values))
        assert run(capsys, home, "ingest", "git")[0] == 0
        assert run(capsys, home, "ingest", "ci")[0] == 0
    with fleet.node("n_luis_mac") as node:
        count = len(node.store)
    use(monkeypatch, Cassette("two_repos_after.json", values))
    code, output = run(capsys, home, "ingest", "git")
    assert code == 0 and "emitted nothing new" in output
    code, output = run(capsys, home, "ingest", "ci")
    assert code == 0 and "emitted nothing new" in output
    with fleet.node("n_luis_mac") as node:
        assert len(node.store) == count
        node.sync()

    # Another node that syncs first finds every fact already in the log.
    with fleet.node("n_ana_mac") as b:
        b.sync()
        for path in linked.values():
            b_link = read_link(path)
            report = IngestReport()
            ingestor = Ingestor(b, Cassette("two_repos_after.json", values).client)
            ingestor.github_repo(b_link, report)
            ingestor.ci_repo(b_link, report)
            assert report.total == 0 and report.skipped > 0


def test_ci_runs_become_evidence_once_completed(
    fleet: Fleet,
    linked: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home = fleet.homes["n_luis_mac"].root
    use(monkeypatch, Cassette("two_repos_before.json", {"session": "none"}))
    code, output = run(capsys, home, "ingest", "ci")
    assert code == 0 and "emitted 1 ci" in output
    use(monkeypatch, Cassette("two_repos_after.json", {"session": "none"}))
    code, output = run(capsys, home, "ingest", "ci")
    assert code == 0 and "emitted 2 ci" in output
    with fleet.node("n_luis_mac") as node:
        evidence = sorted(
            (e["data"]["ref"], e["data"]["result"], e["data"]["repo"])
            for e in node.store.valid_events()
            if e["type"] == "evidence.recorded"
        )
        state = node.state().doc
    assert evidence == [
        ("30433642/1", "success", API),
        ("30433643/1", "failure", API),
        ("30433700/1", "success", WEB),
    ]
    assert sorted(doc["result"] for doc in state["evidence"].values()) == [
        "failure",
        "success",
        "success",
    ]


def test_ci_runs_are_emitted_oldest_first(
    fleet: Fleet,
    linked: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The cassette lists runs newest first, as the API does; evidence rules read the
    # latest evidence in canonical order, which must be the latest run (decision 0103).
    home = fleet.homes["n_luis_mac"].root
    use(monkeypatch, Cassette("two_repos_after.json", {"session": "none"}))
    code, output = run(capsys, home, "ingest", "ci")
    assert code == 0 and "emitted 3 ci" in output
    with fleet.node("n_luis_mac") as node:
        events = {e["id"]: e for e in node.store.valid_events()}
        order = [
            (events[i]["data"]["ref"], events[i]["data"]["workflow"])
            for i in node.store.canonical_ids()
            if events[i]["type"] == "evidence.recorded" and events[i]["data"]["repo"] == API
        ]
    assert order == [("30433642/1", "CI"), ("30433643/1", "CI")]


def test_local_commits_with_trailers_and_deferred_sessions(
    fleet: Fleet, linked: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    home = fleet.homes["n_luis_mac"].root
    api = linked[API]
    with fleet.node("n_luis_mac") as a, fleet.node("n_ana_mac") as b:
        known = start_session(a, fleet.task)
        elsewhere = start_session(b, fleet.task, "codex")  # not synced to A yet
    c1 = commit(api, f"Add limiter\n\nAgatha-Session: {known}")
    commit(api, "No trailer here")
    commit(api, "Bad trailer\n\nAgatha-Session: not-an-event-id")
    c4 = commit(api, f"Ana's work\n\nAgatha-Session: {elsewhere}")

    code, output = run(capsys, home, "ingest", "git", "--no-forge")
    assert code == 0 and "emitted 1 commit" in output and "1 commits wait" in output
    with fleet.node("n_luis_mac") as a:
        deliveries = [e["data"] for e in a.store.valid_events() if e["type"] == "delivery.observed"]
    assert deliveries == [
        {
            "kind": "commit",
            "repo": API,
            "ref": c1,
            "anchors": [{"kind": "commit", "repo": API, "sha": c1}],
            "session": known,
        }
    ]

    with fleet.node("n_ana_mac") as b, fleet.node("n_luis_mac") as a:
        b.sync()
        a.sync()
    code, output = run(capsys, home, "ingest", "git", "--no-forge")
    assert code == 0 and "emitted 1 commit" in output and "wait" not in output
    code, output = run(capsys, home, "ingest", "git", "--no-forge")
    assert code == 0 and "emitted nothing new" in output
    c5 = commit(api, f"More\n\nAgatha-Session: {known}\nAgatha-Session: {elsewhere}")
    code, output = run(capsys, home, "ingest", "git", "--no-forge")
    assert code == 0 and "emitted 1 commit" in output
    with fleet.node("n_luis_mac") as a:
        refs = {
            e["data"]["ref"]: e["data"]
            for e in a.store.valid_events()
            if e["type"] == "delivery.observed"
        }
    assert set(refs) == {c1, c4, c5}
    assert refs[c4]["session"] == elsewhere
    assert refs[c5]["session"] == known and refs[c5]["sessions"] == [known, elsewhere]
    assert task_doc(fleet)["state"] == "in_progress"


def test_a_commit_waits_until_every_trailer_session_is_known(
    fleet: Fleet, linked: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    # Every session in `sessions` is a reference (spec appendix A): none may dangle.
    home = fleet.homes["n_luis_mac"].root
    with fleet.node("n_luis_mac") as a, fleet.node("n_ana_mac") as b:
        known = start_session(a, fleet.task)
        elsewhere = start_session(b, fleet.task, "codex")  # not synced to A yet
    pair = commit(
        linked[API],
        f"Pair work\n\nAgatha-Session: {known}\nAgatha-Session: {elsewhere}"
        f"\nAgatha-Session: {known}",
    )
    code, output = run(capsys, home, "ingest", "git", "--no-forge")
    assert code == 0 and "emitted nothing new" in output and "1 commits wait" in output

    with fleet.node("n_ana_mac") as b, fleet.node("n_luis_mac") as a:
        b.sync()
        a.sync()
    code, output = run(capsys, home, "ingest", "git", "--no-forge")
    assert code == 0 and "emitted 1 commit" in output and "wait" not in output
    with fleet.node("n_luis_mac") as a:
        (data,) = [e["data"] for e in a.store.valid_events() if e["type"] == "delivery.observed"]
        assert a.state().doc["invalid_by_authority"] == []
    assert data["ref"] == pair
    assert data["session"] == known and data["sessions"] == [known, elsewhere]


def test_a_pr_closed_without_merge_is_observed_once(fleet: Fleet, linked: dict[str, Path]) -> None:
    link = read_link(linked[WEB])
    with fleet.node("n_luis_mac") as node:
        values = {"session": start_session(node, fleet.task)}
        reports, cassettes = [], []
        for name in ("closed_pr_before.json", "closed_pr_after.json", "closed_pr_after.json"):
            cassettes.append(Cassette(name, values))
            report = IngestReport()
            Ingestor(node, cassettes[-1].client).github_repo(link, report)
            reports.append(report.emitted)
            if name == "closed_pr_before.json":
                assert node.state().doc["tasks"][fleet.task]["state"] == "in_review"
        closed = [
            e["data"] for e in node.store.valid_events() if e["data"].get("kind") == "pr_closed"
        ]
        task = node.state().doc["tasks"][fleet.task]
    assert reports == [{"commit": 1, "pr_opened": 1}, {"pr_closed": 1}, {}]
    # Closing fetches no commits: the listing is the only request.
    assert [r.url.path for r in cassettes[1].requests] == ["/repos/acme/web/pulls"]
    assert closed == [
        {
            "kind": "pr_closed",
            "repo": WEB,
            "ref": 8,
            "anchors": [{"kind": "pr", "repo": WEB, "number": 8}],
        }
    ]
    assert (task["state"], task["prs"]) == ("in_progress", [])


def test_deployments_include_merge_commits_and_mark_the_task_deployed(
    fleet: Fleet,
    linked: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home = fleet.homes["n_luis_mac"].root
    with fleet.node("n_luis_mac") as node:
        values = {"session": start_session(node, fleet.task)}
    for name in ("two_repos_before.json", "two_repos_after.json"):
        use(monkeypatch, Cassette(name, values))
        assert run(capsys, home, "ingest", "git")[0] == 0
    assert task_doc(fleet)["state"] == "done"
    code, output = run(
        capsys, home, "ingest", "deploy", "--repo", API, "--commit", API_MERGE, "--env", "prod"
    )
    assert code == 0 and "emitted 1 deployment" in output
    assert task_doc(fleet)["state"] == "done"  # acme/web is not deployed yet
    args = ("ingest", "deploy", "--repo", WEB, "--commit", WEB_MERGE, "--env", "prod")
    assert run(capsys, home, *args)[0] == 0
    assert task_doc(fleet)["state"] == "deployed"
    code, output = run(capsys, home, *args)
    assert code == 0 and "emitted nothing new" in output


def test_deploy_of_a_later_commit_includes_merged_prs_it_contains(
    fleet: Fleet, tmp_path: Path
) -> None:
    repo = tmp_path / "svc"
    repo.mkdir()
    git(repo, "init", "-q", "--initial-branch=main")
    merged = commit(repo, "Merge pull request #3")
    later = commit(repo, "Hotfix")
    with fleet.node("n_luis_mac") as node:
        ingestor = Ingestor(node)
        report = IngestReport()
        slug = "github.com/acme/svc"
        pr = {"kind": "pr_merged", "repo": slug, "ref": 3, "anchors": [], "merge_commit": merged}
        ingestor._emit("delivery.observed", "github", pr, report)
        ingestor.deploy(slug, later, "staging", repo, report)
        (deployment,) = [
            e["data"] for e in node.store.valid_events() if e["data"].get("kind") == "deployment"
        ]
    assert deployment["ref"] == f"staging:{later}"
    assert [a["sha"] for a in deployment["anchors"]] == [later, merged]


def test_ingestion_needs_a_registered_node_key(tmp_path: Path) -> None:
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    home = fleet.homes["n_luis_mac"]
    other = home.root.parent / "n_new"
    from agatha_node.config import Home
    from agatha_node.team import join

    new_home = Home(other)
    new_home.init("n_new")
    join(new_home, fleet.remote, "p_luis")
    with TeamNode(new_home, "tm_test") as node, pytest.raises(ConfigError, match="key register"):
        Ingestor(node)


def test_documented_examples_are_accepted(fleet: Fleet) -> None:
    examples = FIXTURES / "github" / "docs-examples"
    pulls = json.loads((examples / "pull-request-simple-items.json").read_text())
    commits = json.loads((examples / "commit-items.json").read_text())
    runs = json.loads((examples / "workflow-run-paginated.json").read_text())
    reviews = json.loads((examples / "pull-request-review-items.json").read_text())
    for run_ in runs["workflow_runs"]:
        run_["status"] = "completed"
        run_["conclusion"] = "success"
    cassette = Cassette("two_repos_before.json")
    cassette.doc["interactions"] = [
        {
            "request": {"method": "GET", "path": "/repos/octocat/hello-world/pulls"},
            "response": {"status": 200, "headers": {}, "body": pulls},
        },
        {
            "request": {"method": "GET", "path": "/repos/octocat/hello-world/pulls/1347/commits"},
            "response": {"status": 200, "headers": {}, "body": commits},
        },
        {
            "request": {"method": "GET", "path": "/repos/octocat/hello-world/pulls/1347/reviews"},
            "response": {"status": 200, "headers": {}, "body": reviews},
        },
        {
            "request": {"method": "GET", "path": "/repos/octocat/hello-world/actions/runs"},
            "response": {"status": 200, "headers": {}, "body": runs},
        },
    ]
    from agatha_node.repos import RepoLink

    link = RepoLink(team="tm_test", repo="github.com/octocat/hello-world")
    with fleet.node("n_luis_mac") as node:
        ingestor = Ingestor(node, cassette.client)
        report = IngestReport()
        ingestor.github_repo(link, report)
        ingestor.ci_repo(link, report)
        assert report.emitted == {"pr_opened": 1, "pr_merged": 1, "ci": 1, "review": 1}
        merged = [
            e["data"] for e in node.store.valid_events() if e["data"].get("kind") == "pr_merged"
        ]
        assert merged[0]["merge_commit"] == "e5bd3914e2e596debea16f433f57875b5b90bcd6"
        assert merged[0]["merged_at"] == "2011-01-26T19:01:12Z"
        (review,) = [
            e["data"] for e in node.store.valid_events() if e["data"].get("kind") == "review"
        ]
        assert review == {
            "kind": "review",
            "result": "approved",
            "reviewer": "octocat",
            "repo": "github.com/octocat/hello-world",
            "ref": "1347/80",
            "refs": [
                {"kind": "pr", "repo": "github.com/octocat/hello-world", "number": 1347},
                {
                    "kind": "commit",
                    "repo": "github.com/octocat/hello-world",
                    "sha": "ecdd80bb57125d7ba9641ffaa4d7d2c19d3f3091",
                },
            ],
        }


def test_serve_ingests_linked_repos_without_duplicates(
    fleet: Fleet, linked: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = fleet.homes["n_luis_mac"]
    with fleet.node("n_luis_mac") as node:
        values = {"session": start_session(node, fleet.task)}
    assert serve.ingest_all(home, Cassette("two_repos_before.json", values).client) == {}
    assert task_doc(fleet)["state"] == "in_review"
    assert serve.ingest_all(home, Cassette("two_repos_after.json", values).client) == {}
    assert task_doc(fleet)["state"] == "done"
    with fleet.node("n_luis_mac") as node:
        count = len(node.store)

    # The serve loop ingests at start and whenever the interval has passed, then
    # syncs; running it again over the same facts emits nothing.
    use(monkeypatch, Cassette("two_repos_after.json", values))
    runs: list[dict[str, str]] = []
    real = serve.ingest_all

    def counted(h: Home) -> dict[str, str]:
        runs.append(real(h))
        return runs[-1]

    monkeypatch.setattr(serve, "ingest_all", counted)
    stop = threading.Event()
    thread = threading.Thread(target=serve.sync_loop, args=(home, stop, 0.01, 0.01))
    thread.start()
    deadline = time.monotonic() + 20
    while len(runs) < 3 and time.monotonic() < deadline:
        time.sleep(0.02)
    stop.set()
    thread.join(timeout=20)
    assert not thread.is_alive() and len(runs) >= 3 and all(r == {} for r in runs)
    with fleet.node("n_luis_mac") as node:
        assert len(node.store) == count
    with fleet.node("n_ana_mac") as b:
        b.sync()  # the loop pushed the ingested facts
        assert b.state().doc["tasks"][fleet.task]["state"] == "done"

    # A failing repository is reported and the others still run.
    (linked[API] / ".agatha" / "repo.toml").unlink()
    errors = real(home, Cassette("two_repos_after.json", values).client)
    assert list(errors) == [f"tm_test {linked[API]}"]


def test_the_serve_loop_ingests_only_when_due(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    stop = threading.Event()
    now = [0.0]

    def clock() -> float:
        now[0] += 100.0  # each reading is 100 s later
        if now[0] > 1000:
            stop.set()
        return now[0]

    def record(name: str) -> Callable[[Home], dict[str, str]]:
        def call(home: Home) -> dict[str, str]:
            calls.append(name)
            return {}

        return call

    def round_all(home: Home, planned: dict[str, Any], ingested: bool) -> dict[str, str]:
        calls.append("round after ingestion" if ingested else "round")
        return {}

    monkeypatch.setattr(serve, "ingest_all", record("ingest"))
    monkeypatch.setattr(serve, "round_all", round_all)
    serve.sync_loop(Home(Path("unused")), stop, 0.0, 300.0, clock)
    assert calls[:2] == ["ingest", "round after ingestion"]
    assert 1 < calls.count("ingest") == calls.count("round after ingestion")
    assert calls.count("round") > 0


def test_ingestion_and_the_serve_loop_survive_network_errors(
    fleet: Fleet, linked: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = fleet.homes["n_luis_mac"]

    def offline(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("offline", request=request)

    def client(host: str, etags: MutableMapping[str, str]) -> github.GitHubClient:
        transport = httpx2.MockTransport(offline)
        return github.GitHubClient(github.api_base(host), "t", transport=transport, etags=etags)

    errors = serve.ingest_all(home, client)
    assert sorted(errors) == sorted(f"tm_test {p}" for p in linked.values())

    calls: list[str] = []
    stop = threading.Event()

    def broken(h: Home) -> dict[str, str]:
        calls.append("ingest")
        raise RuntimeError("unexpected")

    def syncing(h: Home) -> dict[str, str]:
        calls.append("sync")
        if calls.count("sync") == 3:
            stop.set()
        raise RuntimeError("also unexpected")

    monkeypatch.setattr(serve, "ingest_all", broken)
    monkeypatch.setattr(serve, "round_all", lambda h, planned, ingested: syncing(h))
    serve.sync_loop(home, stop, 0.0, 0.001)
    assert calls.count("sync") == 3 and calls.count("ingest") >= 1


# -- a repository's history from a date (R1) ----------------------------------------

HISTORY = "since_history.json"  # acme/api around 2026-10-20, fixtures/github/README.md
PR39 = f"pr:{API}#39"


def history_keys(node: TeamNode) -> set[tuple[str, str]]:
    return {
        (str(e["data"]["kind"]), str(e["data"]["ref"]))
        for e in node.store.valid_events()
        if e["type"] in ("delivery.observed", "evidence.recorded")
    }


def test_since_imports_the_history_from_a_date_as_changes_without_a_task(
    fleet: Fleet,
    linked: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home = fleet.homes["n_luis_mac"].root
    api = str(linked[API])
    use(monkeypatch, Cassette(HISTORY))
    code, output = run(capsys, home, "ingest", "git", "--path", api, "--since", "2026-10-20")
    assert code == 0, output
    assert "2 pr_opened" in output and "1 pr_merged" in output and "1 review" in output
    code, output = run(capsys, home, "ingest", "ci", "--path", api, "--since", "2026-10-20")
    assert code == 0 and "emitted 1 ci" in output, output
    with fleet.node("n_luis_mac") as node:
        # #38 merged before the date though updated after it, #37 closed without merge,
        # #36 older than the date: none is imported, nor the run of 10-12.
        assert history_keys(node) == {
            ("pr_opened", "40"),
            ("pr_opened", "39"),
            ("pr_merged", "39"),
            ("review", "39/6001"),
            ("ci", "50000002/1"),
        }
        doc = node.state().doc
        assert doc["prs"][PR39]["tasks"] == [] and doc["prs"][PR39]["state"] == "merged"
        assert api_summary(doc)["changes_without_task"] == [PR39]
        merged = next(
            e["data"] for e in node.store.valid_events() if e["data"].get("kind") == "pr_merged"
        )
        assert merged["merged_at"] == "2026-10-22T15:00:00Z"
        assert "changed_files" not in merged  # the merge commit is not in the clone

    code, output = run(
        capsys, home, "report", "changes", "--from", "2026-10-20", "--to", "2026-10-27",
        "--utc-offset", "+00:00", "--format", "md",
    )  # fmt: skip
    assert code == 0, output
    assert "| Changes without a task | 1 of 1 |" in output
    assert "acme/api#39: change without a task" in output
    assert "none: a change without a task" in output

    # The regular ingestion goes on from there and finds nothing new.
    with fleet.node("n_luis_mac") as node:
        count = len(node.store)
    use(monkeypatch, Cassette(HISTORY))
    code, output = run(capsys, home, "ingest", "git", "--path", api)
    assert code == 0 and "emitted nothing new" in output, output
    code, output = run(capsys, home, "ingest", "ci", "--path", api)
    assert code == 0 and "emitted nothing new" in output, output
    with fleet.node("n_luis_mac") as node:
        assert len(node.store) == count


def test_since_after_the_regular_ingestion_lists_without_a_conditional_request(
    fleet: Fleet,
    linked: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home = fleet.homes["n_luis_mac"].root
    api = str(linked[API])
    use(monkeypatch, Cassette(HISTORY))
    code, output = run(capsys, home, "ingest", "git", "--path", api)
    assert code == 0, output
    assert "4 pr_opened" in output and "3 pr_merged" in output  # every PR but #37
    with fleet.node("n_luis_mac") as node:
        count = len(node.store)
        cursor = Ingestor(node).cursors[f"github-pulls:{API}"]

    # The listing's ETag is stored, but `--since` must read it whole: a 304 would hide it.
    cassette = Cassette(HISTORY)
    use(monkeypatch, cassette)
    code, output = run(capsys, home, "ingest", "git", "--path", api, "--since", "2026-10-01")
    assert code == 0 and "emitted nothing new" in output, output
    pulls = [r for r in cassette.requests if r.url.path == "/repos/acme/api/pulls"]
    assert pulls and all("if-none-match" not in r.headers for r in pulls)
    with fleet.node("n_luis_mac") as node:
        assert len(node.store) == count
        assert Ingestor(node).cursors[f"github-pulls:{API}"] == cursor  # never moved back


@pytest.mark.parametrize(
    ("since", "listed"),
    [("2026-10-20", ">=2026-10-20T00:00:00Z"), ("2026-10-22T15:00:00Z", ">=2026-10-22T15:00:00Z")],
)
def test_since_takes_a_date_or_a_utc_time(
    fleet: Fleet,
    linked: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    since: str,
    listed: str,
) -> None:
    home = fleet.homes["n_luis_mac"].root
    cassette = Cassette(HISTORY)
    use(monkeypatch, cassette)
    code, output = run(capsys, home, "ingest", "ci", "--path", str(linked[API]), "--since", since)
    assert code == 0 and "emitted 1 ci" in output, output
    assert cassette.requests[0].url.params["created"] == listed


@pytest.mark.parametrize("since", ["2 weeks ago", "2026-02-30", "2026-10-20T10:00:00+02:00"])
def test_since_refuses_other_forms(
    fleet: Fleet, linked: dict[str, Path], capsys: pytest.CaptureFixture[str], since: str
) -> None:
    home = fleet.homes["n_luis_mac"].root
    for command in ("git", "ci"):
        code, output = run(capsys, home, "ingest", command, "--since", since)
        assert code == 2 and "expected YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ" in output


# -- more than 1,000 runs since a date ------------------------------------------


def many_runs(count: int, start: datetime, step: timedelta) -> list[dict[str, Any]]:
    """`count` completed runs from `start`, one every `step`, shaped like the recorded
    run 50000002 of `since_history.json`; every fifth one shares its predecessor's
    second, so windows meet inside a second."""
    recorded = Cassette(HISTORY).doc["interactions"]
    template = next(
        i["response"]["body"]["workflow_runs"][0]
        for i in recorded
        if i["request"]["path"].endswith("/actions/runs")
    )
    runs, moment = [], start
    for n in range(count):
        if n % 5:
            moment += step
        run_id = 60000000 + n
        runs.append(
            {
                **template,
                "id": run_id,
                "run_number": n + 1,
                "head_sha": f"{run_id:040x}",
                "created_at": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "updated_at": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "run_started_at": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "url": f"https://api.github.com/repos/acme/api/actions/runs/{run_id}",
            }
        )
    return runs


def listed(listing: RunsListing) -> list[str]:
    """`created` of each listing, its later pages left out."""
    return [
        str(r.url.params.get("created")) for r in listing.requests if "page" not in r.url.params
    ]


@pytest.mark.parametrize("capped_count", [False, True])
def test_since_past_the_cap_ingests_every_run_through_windows(
    fleet: Fleet,
    linked: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    capped_count: bool,
) -> None:
    home = fleet.homes["n_luis_mac"].root
    api = str(linked[API])
    runs = many_runs(2500, datetime(2026, 3, 2, 8, tzinfo=UTC), timedelta(minutes=97))
    listing = RunsListing(runs, capped_count=capped_count)
    use(monkeypatch, listing)
    code, output = run(capsys, home, "ingest", "ci", "--path", api, "--since", "2026-03-02")
    assert code == 0 and "emitted 2500 ci" in output, output
    assert any(".." in created for created in listed(listing))
    with fleet.node("n_luis_mac") as node:
        assert {ref for kind, ref in history_keys(node) if kind == "ci"} == {
            f"{r['id']}/1" for r in runs
        }
        count = len(node.store)

    # Running it again, and the regular ingestion after it, emit nothing new.
    for argv in (("--since", "2026-03-02"), ()):
        use(monkeypatch, RunsListing(runs, capped_count=capped_count))
        code, output = run(capsys, home, "ingest", "ci", "--path", api, *argv)
        assert code == 0 and "emitted nothing new" in output, output
    with fleet.node("n_luis_mac") as node:
        assert len(node.store) == count


def test_a_listing_that_reaches_the_cap_is_split_into_windows() -> None:
    since = "2026-03-02T00:00:00Z"
    runs = many_runs(1000, datetime(2026, 3, 2, 8, tzinfo=UTC), timedelta(minutes=7))
    listing = RunsListing(runs)
    client = listing.client("github.com", {})
    got = [r["id"] for r in client.runs("acme", "api", since)]
    assert sorted(got) == sorted(r["id"] for r in runs)  # each once
    windows = listed(listing)
    assert windows[0] == f">={since}"
    first = f"{since}..{runs[-1]['created_at']}"
    assert windows[1] == first  # exactly the cap again: halved
    assert len(windows) > 3 and all(".." in w for w in windows[1:])

    # One run fewer: one listing, followed page by page.
    listing = RunsListing(runs[:999])
    client = listing.client("github.com", {})
    assert len(list(client.runs("acme", "api", since))) == 999
    assert listed(listing) == [f">={since}"] and len(listing.requests) == 10


def test_a_second_that_reaches_the_cap_is_listed_as_it_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runs = many_runs(5, datetime(2026, 3, 2, 8, tzinfo=UTC), timedelta(0))
    listing = RunsListing(runs, cap=3)
    monkeypatch.setattr(github, "RESULT_CAP", 3)
    got = list(listing.client("github.com", {}).runs("acme", "api", "2026-03-02T00:00:00Z"))
    assert len(got) == 3  # one second cannot be split
    assert "2026-03-02T08:00:00Z..2026-03-02T08:00:00Z" in listed(listing)
