"""Session summaries in separable content (docs/spec-questions/0008, decision 0047).

Summaries are redacted, encrypted with the initiative's scope key, kept on the
log's history-free `content` branch and read back by every reader node;
`content.suppressed` makes them unreadable while event ids and the rest of the
projection stay the same.
"""

import stat
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import anyio
import pytest
from agatha_core import content as core_content
from agatha_core.canonical import parse_json
from agatha_node import content, session
from agatha_node.api import create_app
from agatha_node.cli import main
from agatha_node.config import Home
from agatha_node.gateway import Gateway, find_repo
from agatha_node.mcp_server import build_server
from agatha_node.team import encryption_key_draft, join, node_key_draft
from fastapi.testclient import TestClient
from mcp import Client
from nodekit import Fleet, found_team, git

FAKE_TOKEN = "ghp_" + "Zx9" * 12  # assembled at run time: no secret in the repository


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path, encryption=True)


def gateway_for(fleet: Fleet, node: str, tmp_path: Path) -> Callable[[], Gateway]:
    """Gateways of one node's daemon (TestClient) from its own linked clone of `api`."""
    home = fleet.homes[node]
    repo = tmp_path / f"api-{node}"
    repo.mkdir()
    git(repo, "init", "-q", "--initial-branch=main")
    git(repo, "remote", "add", "origin", "git@github.com:acme/api.git")
    (repo / "README.md").write_text("api\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    assert main(["--home", str(home.root), "repo", "link", "--path", str(repo)]) == 0
    app = create_app(home)
    linked = find_repo(repo)

    def make() -> Gateway:
        return Gateway(home, repo=linked, http=TestClient(app))

    return make


def call(server: Any, name: str, args: dict[str, Any] | None = None) -> Any:
    async def run() -> Any:
        async with Client(server) as client:
            result = await client.call_tool(name, args or {})
            assert not result.is_error, result.content
            return result.structured_content

    return anyio.run(run)


def summarize(gateway: Callable[[], Gateway], task: str, text: str, level: int = 2) -> Any:
    gw = gateway()
    started = session.start(gw, task, "claude-code", level)
    ended = session.end(gateway(), "claude-code", text)
    assert ended is not None and ended.id == started.id
    return ended


def sync(fleet: Fleet, *nodes: str) -> None:
    for name in nodes:
        with fleet.node(name) as node:
            node.sync()


def branch_files(fleet: Fleet, tmp_path: Path) -> list[str]:
    """Paths on the remote's `content` branch, read from a fresh clone."""
    clone = tmp_path / f"inspect-{len(list(tmp_path.glob('inspect-*')))}"
    git(tmp_path, "clone", "-q", fleet.remote, clone.name)
    if not git(clone, "ls-remote", "--heads", "origin", "content"):
        return []
    git(clone, "fetch", "-q", "origin", "content")
    return git(clone, "ls-tree", "-r", "--name-only", "FETCH_HEAD").splitlines()


def branch_history(fleet: Fleet, tmp_path: Path) -> int:
    clone = tmp_path / f"history-{len(list(tmp_path.glob('history-*')))}"
    git(tmp_path, "clone", "-q", fleet.remote, clone.name)
    git(clone, "fetch", "-q", "origin", "content")
    return int(git(clone, "rev-list", "--count", "FETCH_HEAD"))


def context_of(gateway: Callable[[], Gateway], task: str) -> Any:
    return call(build_server(gateway, "claude-code"), "agatha_task_context", {"task": task})


# -- writing and reading ------------------------------------------------------------------


def test_summary_is_redacted_encrypted_synced_and_read_by_both_nodes(
    fleet: Fleet, tmp_path: Path
) -> None:
    luis = gateway_for(fleet, "n_luis_mac", tmp_path)
    ana = gateway_for(fleet, "n_ana_mac", tmp_path)
    text = f"Added backoff to retries; discarded immediate retry. token {FAKE_TOKEN}"
    ended = summarize(luis, fleet.task, text)
    assert ended.summary == "recorded"

    with fleet.node("n_luis_mac") as node:
        doc = node.state().doc
        stored = b"".join(row.body for row in node.store.rows())
    summary = doc["sessions"][ended.id]["content"]
    assert summary["suppressed"] is False and core_content.is_key_scope(summary["key_scope"])
    assert b"backoff" not in stored and FAKE_TOKEN.encode() not in stored

    sync(fleet, "n_luis_mac", "n_ana_mac")
    paths = branch_files(fleet, tmp_path)
    scope_dir = f"scopes/{summary['key_scope']}"
    assert content.blob_path_of(summary) in paths
    assert sorted(p for p in paths if p.startswith(scope_dir + "/wraps/")) == [
        f"{scope_dir}/wraps/k_ana_mac_x25519.json",
        f"{scope_dir}/wraps/k_luis_mac_x25519.json",
    ]
    for home in fleet.homes.values():
        files = [p for p in home.root.rglob("*") if p.is_file()]
        assert not any(FAKE_TOKEN.encode() in p.read_bytes() for p in files)
        assert not any(b"backoff" in p.read_bytes() for p in files)

    for gateway in (luis, ana):
        found = context_of(gateway, fleet.task)["sessions"][ended.id]["summary"]
        assert found["state"] == "available"
        assert found["text"].startswith("Added backoff to retries; discarded immediate retry.")
        assert "[REDACTED]" in found["text"] and FAKE_TOKEN not in found["text"]

    # The same initiative reuses its key; the branch stays one commit.
    second = summarize(ana, fleet.task, "Second summary")
    sync(fleet, "n_ana_mac", "n_luis_mac")
    with fleet.node("n_luis_mac") as node:
        again = node.state().doc["sessions"][second.id]["content"]
    assert again["key_scope"] == summary["key_scope"]
    assert context_of(luis, fleet.task)["sessions"][second.id]["summary"]["text"] == (
        "Second summary"
    )
    assert branch_history(fleet, tmp_path) == 1


def test_mcp_end_session_with_summary(fleet: Fleet, tmp_path: Path) -> None:
    luis = gateway_for(fleet, "n_luis_mac", tmp_path)
    server = build_server(luis, "claude-code")
    started = call(server, "agatha_start_session", {"task": fleet.task})
    result = call(server, "agatha_end_session", {"summary": "Done: limiter"})
    assert result == {"session": started["session"], "summary": "recorded"}
    found = context_of(luis, fleet.task)["sessions"][started["session"]]["summary"]
    assert found == {"state": "available", "text": "Done: limiter"}


def test_summary_not_recorded_at_trace_level_1_or_without_a_key(
    fleet: Fleet, tmp_path: Path
) -> None:
    luis = gateway_for(fleet, "n_luis_mac", tmp_path)
    low = summarize(luis, fleet.task, "level one", level=1)
    assert low.summary == "not recorded: trace level 1 records no free text"
    with fleet.node("n_luis_mac") as node:
        assert "content" not in node.state().doc["sessions"][low.id]

    bare = found_team(tmp_path / "bare", nodes={"n_eva_mac": "p_eva"})
    eva = gateway_for(bare, "n_eva_mac", tmp_path / "bare")
    ended = summarize(eva, bare.task, "no key yet")
    assert ended.summary.startswith("not recorded: this node has no registered encryption key")
    assert "agatha key register --encryption" in ended.summary
    with bare.node("n_eva_mac") as node:
        assert node.state().doc["sessions"][ended.id]["state"] == "ended"


def test_a_reader_who_joins_later_gets_a_wrap_at_the_next_sync(
    fleet: Fleet, tmp_path: Path
) -> None:
    luis = gateway_for(fleet, "n_luis_mac", tmp_path)
    ended = summarize(luis, fleet.task, "Before Eva joined")
    sync(fleet, "n_luis_mac")

    home = Home(tmp_path / "n_eva_mac")
    config = home.init("n_eva_mac")
    with fleet.node("n_luis_mac") as node:
        fleet.team.add_person(node.store, "p_eva", roles=("observer",))
        fleet.team.register_node(node.store, node_key_draft(home, config, fleet.team.team, "p_eva"))
        fleet.team.register_node(
            node.store, encryption_key_draft(home, config, fleet.team.team, "p_eva")
        )
        node.sync()  # pushes the events, then wraps the key for Eva's new key
    joined, _ = join(home, fleet.remote, "p_eva")
    assert joined == fleet.team.team
    fleet.homes["n_eva_mac"] = home
    eva = gateway_for(fleet, "n_eva_mac", tmp_path)
    found = context_of(eva, fleet.task)["sessions"][ended.id]["summary"]
    assert found == {"state": "available", "text": "Before Eva joined"}


def test_concurrent_content_pushes_both_survive(fleet: Fleet, tmp_path: Path) -> None:
    luis = gateway_for(fleet, "n_luis_mac", tmp_path)
    ana = gateway_for(fleet, "n_ana_mac", tmp_path)
    first = summarize(luis, fleet.task, "From Luis")
    second = summarize(ana, fleet.task, "From Ana")
    sync(fleet, "n_luis_mac", "n_ana_mac", "n_luis_mac")
    with fleet.node("n_luis_mac") as node:
        doc = node.state().doc
    paths = branch_files(fleet, tmp_path)
    for ended in (first, second):
        assert content.blob_path_of(doc["sessions"][ended.id]["content"]) in paths
    texts = {s: v["summary"]["text"] for s, v in context_of(luis, fleet.task)["sessions"].items()}
    assert texts == {first.id: "From Luis", second.id: "From Ana"}
    assert branch_history(fleet, tmp_path) == 1


def test_wrap_records_of_unknown_signers_are_dropped(fleet: Fleet, tmp_path: Path) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    luis = gateway_for(fleet, "n_luis_mac", tmp_path)
    with fleet.node("n_luis_mac") as node:
        doc = node.state().doc
        keys = content.registered_keys(node, doc)
    stranger = Ed25519PrivateKey.generate()
    planted_scope = core_content.new_key_scope()
    record = core_content.make_wrap_record(
        fleet.team.team,
        fleet.initiative,
        planted_scope,
        "k_luis_mac_x25519",
        keys["k_luis_mac_x25519"].public_key,
        core_content.new_scope_key(),
        stranger,
        "k_luis_mac",  # claims a registered key id, signed with another key
    )
    planted = fleet.homes["n_luis_mac"].team_dir(fleet.team.team) / "content"
    target = planted / core_content.wrap_path(planted_scope, "k_luis_mac_x25519")
    target.parent.mkdir(parents=True)
    target.write_bytes(core_content.record_file_bytes(record))

    ended = summarize(luis, fleet.task, "Not with the planted key")
    with fleet.node("n_luis_mac") as node:
        used = node.state().doc["sessions"][ended.id]["content"]["key_scope"]
        node.sync()
    assert used != planted_scope
    assert not target.exists()
    assert not any(p.startswith(f"scopes/{planted_scope}") for p in branch_files(fleet, tmp_path))


# -- suppression ------------------------------------------------------------------------


def test_suppression_makes_summaries_unreadable_and_keeps_ids_and_projection(
    fleet: Fleet, tmp_path: Path
) -> None:
    luis = gateway_for(fleet, "n_luis_mac", tmp_path)
    ana = gateway_for(fleet, "n_ana_mac", tmp_path)
    ended = summarize(luis, fleet.task, "Personal data that must go")
    sync(fleet, "n_luis_mac", "n_ana_mac")
    with fleet.node("n_ana_mac") as node:
        before_ids = [e["id"] for e in node.store.valid_events()]
        before = node.state().doc
    key_scope = before["sessions"][ended.id]["content"]["key_scope"]
    clones = {n: fleet.homes[n].log_dir(fleet.team.team) for n in ("n_luis_mac", "n_ana_mac")}
    old_commit = git(clones["n_ana_mac"], "rev-parse", "refs/remotes/origin/content")
    blob_file = (
        fleet.homes["n_ana_mac"].team_dir(fleet.team.team)
        / "content"
        / content.blob_path_of(before["sessions"][ended.id]["content"])
    )
    old_blob = git(clones["n_ana_mac"], "hash-object", str(blob_file))
    assert context_of(ana, fleet.task)["sessions"][ended.id]["summary"]["state"] == "available"

    with fleet.node("n_luis_mac") as node:
        suppression = fleet.team.submit(node.store, "content.suppressed", {"key_scope": key_scope})
        node.sync()
    sync(fleet, "n_ana_mac")

    with fleet.node("n_ana_mac") as node:
        after_ids = [e["id"] for e in node.store.valid_events()]
        after = node.state().doc
    assert after_ids == [*before_ids, suppression["id"]]
    assert after["sessions"][ended.id]["content"]["suppressed"] is True
    assert after["suppressed_scopes"] == [key_scope]
    unchanged = {k: v for k, v in after.items() if k not in ("suppressed_scopes", "events", "at")}
    expected = {k: v for k, v in before.items() if k not in ("suppressed_scopes", "events", "at")}
    expected["sessions"][ended.id]["content"]["suppressed"] = True
    assert unchanged == expected

    for gateway, name in ((luis, "n_luis_mac"), (ana, "n_ana_mac")):
        found = context_of(gateway, fleet.task)["sessions"][ended.id]["summary"]
        assert found == {"state": "suppressed"}
        local = fleet.homes[name].team_dir(fleet.team.team) / "content" / "scopes" / key_scope
        assert not local.exists()
        for gone in (old_commit, old_blob):  # expired reflogs and gc: not on this disk
            with pytest.raises(subprocess.CalledProcessError):
                git(clones[name], "cat-file", "-e", gone)
    assert not any(p.startswith(f"scopes/{key_scope}/") for p in branch_files(fleet, tmp_path))
    assert branch_history(fleet, tmp_path) == 1

    # The next summary of the initiative gets a new scope key.
    later = summarize(luis, fleet.task, "After the suppression")
    with fleet.node("n_luis_mac") as node:
        new_scope = node.state().doc["sessions"][later.id]["content"]["key_scope"]
    assert new_scope != key_scope
    assert context_of(luis, fleet.task)["sessions"][later.id]["summary"]["text"] == (
        "After the suppression"
    )


def test_suppressed_scope_pushed_back_by_a_late_node_is_dropped_again(
    fleet: Fleet, tmp_path: Path
) -> None:
    luis = gateway_for(fleet, "n_luis_mac", tmp_path)
    ended = summarize(luis, fleet.task, "Will be suppressed")
    sync(fleet, "n_luis_mac", "n_ana_mac")
    old = tmp_path / "old-node"
    git(tmp_path, "clone", "-q", fleet.remote, old.name)
    git(old, "fetch", "-q", "origin", "content")
    stale = git(old, "rev-parse", "FETCH_HEAD")
    with fleet.node("n_luis_mac") as node:
        key_scope = node.state().doc["sessions"][ended.id]["content"]["key_scope"]
        fleet.team.submit(node.store, "content.suppressed", {"key_scope": key_scope})
        node.sync()
    assert not any(p.startswith(f"scopes/{key_scope}/") for p in branch_files(fleet, tmp_path))
    # A node that never saw the suppression pushes its old content back.
    git(old, "push", "-q", "--force", "origin", f"{stale}:refs/heads/content")
    assert any(p.startswith(f"scopes/{key_scope}/") for p in branch_files(fleet, tmp_path))
    sync(fleet, "n_ana_mac")
    assert not any(p.startswith(f"scopes/{key_scope}/") for p in branch_files(fleet, tmp_path))
    with fleet.node("n_ana_mac") as node:
        store = content.ContentStore(node.home.team_dir(node.team) / "content")
        assert key_scope not in store.scopes()


# -- CLI ----------------------------------------------------------------------------------


def test_key_register_encryption_drafts_the_key_for_the_sign_page(tmp_path: Path) -> None:
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    home = fleet.homes["n_luis_mac"]
    args = ["--home", str(home.root), "key", "register", "--encryption", "--port", "1"]
    assert main(args) == 0
    key_file = home.encryption_key_path("n_luis_mac")
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
    waiting = [d for d in node_drafts(home, fleet.team.team) if d["type"] == "key.registered"]
    assert len(waiting) == 1
    data = waiting[0]["data"]
    assert data["key"] == "k_luis_mac_x25519" and data["key_class"] == "encryption"
    assert data["node"] == "n_luis_mac" and data["person"] == "p_luis"
    assert data["public_key"] == core_content.public_key_b64url(
        core_content.decode_private_key(key_file.read_text())
    )
    assert waiting[0]["actor"] == {"kind": "person", "person": "p_luis"}
    # Running it again neither replaces the key nor drafts it twice.
    assert main(args) == 0
    assert len(node_drafts(home, fleet.team.team)) == 1


def node_drafts(home: Home, team: str) -> list[dict[str, Any]]:
    from agatha_node import drafts

    return [d.body for d in drafts.team_drafts(home, team)]


def test_cli_session_end_with_summary_and_content_status(
    fleet: Fleet,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    luis = gateway_for(fleet, "n_luis_mac", tmp_path)
    gw = luis()
    assert gw.repo is not None
    root = str(fleet.homes["n_luis_mac"].root)
    repo = str(gw.repo.root)
    monkeypatch.setenv("AGATHA_API_URL", "http://127.0.0.1:9")  # daemon down: in-process, outbox
    assert main(["--home", root, "session", "start", "--task", fleet.task, "--path", repo]) == 0
    summary_file = tmp_path / "summary.txt"
    summary_file.write_text("From a file\n")
    code = main(
        ["--home", root, "session", "end", "--path", repo, "--summary-file", str(summary_file)]
    )
    assert code == 0
    assert "summary recorded" in capsys.readouterr().out
    outbox = list((gw.repo.root / ".agatha" / "outbox").glob("*.json"))
    assert len(outbox) == 1
    queued = parse_json(outbox[0].read_bytes())["draft"]
    assert set(queued["content"]) == {"hash", "cipher", "key_scope"}
    assert b"From a file" not in outbox[0].read_bytes()

    assert main(["--home", root, "sync"]) == 0
    assert main(["--home", root, "content", "status"]) == 0
    status = capsys.readouterr().out
    assert queued["content"]["key_scope"] in status
    assert "1 blob" in status and "2 wraps" in status and "readable here" in status
