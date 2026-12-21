"""Git log sync: two nodes, one bare remote (phase 2 acceptance, first item)."""

import json
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from agatha_core.ids import compute_id, event_file_bytes, event_path
from agatha_core.validate import Status
from agatha_node.gitcmd import GitError
from agatha_node.sync import LogRepo, SyncError
from agatha_node.team import TeamNode
from nodekit import Fleet, found_team, git


def emit_work(node: TeamNode, task: str, tool: str, steps: int) -> list[str]:
    """A session on the task with some steps, all signed by the node."""
    emitter = node.emitter
    session, result = emitter.emit(
        "session.started", emitter.agent_actor(tool), {"task": task, "trace_level": 2}
    )
    assert result.status is Status.VALID
    ids = [session["id"]]
    for _ in range(steps):
        step, result = emitter.emit(
            "step.recorded", emitter.agent_actor(tool), {"session": session["id"], "anchors": []}
        )
        assert result.status is Status.VALID
        ids.append(step["id"])
    return ids


def remote_files(fleet: Fleet, tmp_path: Path) -> set[str]:
    check = tmp_path / "check"
    if check.exists():
        git(check, "pull", "-q", "origin", "main")
    else:
        git(tmp_path, "clone", "-q", fleet.remote, "check")
    return {str(p.relative_to(check)) for p in (check / "events").glob("*/*")}


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path)


def test_join_imports_the_log_and_both_nodes_see_the_same_state(fleet: Fleet) -> None:
    with fleet.node("n_luis_mac") as a, fleet.node("n_ana_mac") as b:
        assert a.state().to_json() == b.state().to_json()
        assert a.node_key_registered() and b.node_key_registered()
        assert a.state().doc["tasks"][fleet.task]["state"] == "open"


def test_concurrent_emits_then_sync_give_the_same_state(fleet: Fleet, tmp_path: Path) -> None:
    with fleet.node("n_luis_mac") as a, fleet.node("n_ana_mac") as b:
        a_ids = emit_work(a, fleet.task, "claude-code", 5)
        b_ids = emit_work(b, fleet.task, "codex", 7)
        # Concurrent: neither node has seen the other's events.
        assert not set(a_ids) & {e["id"] for e in b.store.valid_events()}
        a.sync()
        b.sync()
        a.sync()
        state = a.state()
        assert state.to_json() == b.state().to_json()
        doc = state.doc
        assert doc["invalid_by_authority"] == []
        assert len(doc["tasks"][fleet.task]["sessions"]) == 2
        assert doc["tasks"][fleet.task]["state"] == "in_progress"
        valid = {e["id"] for e in a.store.valid_events()}
        assert set(a_ids) | set(b_ids) <= valid
        assert remote_files(fleet, tmp_path) == {event_path(i) for i in valid}
        # The two heads of the concurrent branches; the next event merges them.
        assert len(a.store.heads()) == 2
        merged, result = a.emitter.emit(
            "signal.raised",
            a.emitter.agent_actor("claude-code"),
            {"severity": 1, "reason": "merge", "anchors": []},
        )
        assert result.status is Status.VALID
        assert merged["parents"] == sorted([a_ids[-1], b_ids[-1]])


def test_a_rejected_push_is_retried_after_pulling(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    with fleet.node("n_luis_mac") as a, fleet.node("n_ana_mac") as b:
        emit_work(a, fleet.task, "claude-code", 2)
        b_ids = emit_work(b, fleet.task, "codex", 2)
        original_pull = LogRepo.pull
        calls = []

        def pull_then_race(repo: LogRepo) -> None:
            original_pull(repo)
            calls.append(repo.node)
            if repo.node == "n_luis_mac" and calls.count("n_luis_mac") == 1:
                b.sync()  # B pushes between A's pull and A's push

        monkeypatch.setattr(LogRepo, "pull", pull_then_race)
        result = a.sync()
        assert result.attempts == 2
        assert set(b_ids) <= {e["id"] for e in a.store.valid_events()}
        monkeypatch.undo()
        b.sync()
        assert a.state().to_json() == b.state().to_json()


def test_sync_rounds_in_parallel_threads_converge(fleet: Fleet) -> None:
    errors: list[BaseException] = []

    def work(name: str, tool: str) -> None:
        try:
            with fleet.node(name) as node:
                for _ in range(3):
                    emit_work(node, fleet.task, tool, 3)
                    for _attempt in range(3):
                        try:
                            node.sync()
                            break
                        except SyncError:
                            continue
        except BaseException as exc:  # reported by the main thread
            errors.append(exc)

    threads = [
        threading.Thread(target=work, args=("n_luis_mac", "claude-code")),
        threading.Thread(target=work, args=("n_ana_mac", "codex")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    with fleet.node("n_luis_mac") as a, fleet.node("n_ana_mac") as b:
        a.sync()
        b.sync()
        a.sync()
        assert a.state().to_json() == b.state().to_json()
        assert len(a.state().doc["tasks"][fleet.task]["sessions"]) == 6


def test_misnamed_files_are_reported_and_not_imported(fleet: Fleet, tmp_path: Path) -> None:
    with fleet.node("n_luis_mac") as a, fleet.node("n_ana_mac") as b:
        (step,) = emit_work(a, fleet.task, "claude-code", 0)
        event = a.store.get(step)
        assert event is not None and event.event is not None
        # Someone else pushes a misnamed copy straight to the remote.
        wrong = event_path("sha256:" + "0" * 64)
        git(tmp_path, "clone", "-q", fleet.remote, "other")
        target = tmp_path / "other" / wrong
        target.parent.mkdir(parents=True, exist_ok=True)  # a real id may start with 00
        target.write_bytes(event_file_bytes(event.event))
        git(tmp_path / "other", "add", "--", wrong)
        git(tmp_path / "other", "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "x")
        git(tmp_path / "other", "push", "-q", "origin", "HEAD:main")
        result = a.sync()
        assert result.misnamed == [wrong]
        result = b.sync()
        assert result.misnamed == [wrong]
        assert b.store.get("sha256:" + "0" * 64) is None
        assert b.store.get(step) is not None  # the correctly named copy was pushed too


def cut_after_add(monkeypatch: pytest.MonkeyPatch, repo: LogRepo) -> None:
    """The next `git commit` in `repo` meets an `index.lock`, as when another git
    process (the CLI's sync while serve syncs) holds the clone's index."""
    original = LogRepo.git

    def git_with_a_held_index(self: LogRepo, *args: str) -> str:
        if self is repo and "commit" in args:
            (self.path / ".git" / "index.lock").touch()
            monkeypatch.setattr(LogRepo, "git", original)
        return original(self, *args)

    monkeypatch.setattr(LogRepo, "git", git_with_a_held_index)


def test_an_event_file_left_staged_is_committed_by_the_next_sync(
    fleet: Fleet, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with fleet.node("n_luis_mac") as a, fleet.node("n_ana_mac") as b:
        ids = emit_work(a, fleet.task, "claude-code", 1)
        cut_after_add(monkeypatch, a.log)
        with pytest.raises(SyncError, match=r"index\.lock"):
            a.sync()
        # The cause seen on 2026-10-30: staged, never committed.
        (a.log.path / ".git" / "index.lock").unlink()
        staged = {path for status, path in a.log.changes() if status == "A "}
        assert staged == {event_path(i) for i in ids}
        # Another node pushes meanwhile, so the recovering sync must pull too.
        b_ids = emit_work(b, fleet.task, "codex", 1)
        b.sync()
        a.log.forget_remote()
        with pytest.raises(GitError, match="uncommitted changes"):
            a.log.pull()  # what every later round met before this fix
        emit_work(a, fleet.task, "claude-code", 1)  # written on the node meanwhile
        result = a.sync()
        assert result.recovered == len(ids)
        assert a.log.changes() == []
        assert "agatha: 2 events from n_luis_mac" in git(a.log.path, "log", "--format=%s")
        assert set(b_ids) <= {e["id"] for e in a.store.valid_events()}
        valid = {e["id"] for e in a.store.valid_events()}
        assert remote_files(fleet, tmp_path) == {event_path(i) for i in valid}
        b.sync()
        assert a.state().to_json() == b.state().to_json()


def test_an_untracked_event_file_of_a_cut_round_is_committed(fleet: Fleet, tmp_path: Path) -> None:
    with fleet.node("n_luis_mac") as a:
        (step,) = emit_work(a, fleet.task, "claude-code", 0)
        event = a.store.get(step)
        assert event is not None and event.event is not None
        a.log.write(event_path(step), event_file_bytes(event.event))  # cut before `git add`
        result = a.sync()
        assert result.recovered == 1
        assert event_path(step) in remote_files(fleet, tmp_path)


@pytest.mark.parametrize("change", ["modified", "outside", "misnamed", "unknown_event", "staged"])
def test_sync_stops_on_changes_the_node_did_not_make_and_names_them(
    fleet: Fleet, tmp_path: Path, change: str
) -> None:
    with fleet.node("n_luis_mac") as a:
        (step,) = emit_work(a, fleet.task, "claude-code", 0)
        a.sync()
        event = a.store.get(step)
        assert event is not None and event.event is not None
        if change == "modified":  # a committed event file edited by hand
            rel = event_path(step)
            (a.log.path / rel).write_bytes(event_file_bytes(event.event) + b"\n")
        elif change == "outside":
            rel = "notes.txt"
            a.log.write(rel, b"hello")
        elif change == "misnamed":
            rel = event_path("sha256:" + "0" * 64)
            a.log.write(rel, event_file_bytes(event.event))
        elif change == "unknown_event":  # named after its id, but not a valid event
            body = {"type": "step.recorded", "data": {}}
            rel = event_path(compute_id(body))
            a.log.write(rel, json.dumps(body).encode())
        else:  # staged, and edited after staging
            rel = "notes.txt"
            a.log.write(rel, b"hello")
            git(a.log.path, "add", "--", rel)
        head = git(a.log.path, "rev-parse", "HEAD")
        before = (a.log.path / rel).read_bytes()
        with pytest.raises(SyncError, match=re.escape(rel)):
            a.sync()
        assert git(a.log.path, "rev-parse", "HEAD") == head  # nothing committed
        assert (a.log.path / rel).read_bytes() == before  # nothing reverted


def test_one_sync_at_a_time_per_clone(fleet: Fleet) -> None:
    with fleet.node("n_luis_mac") as a:
        emit_work(a, fleet.task, "claude-code", 1)
        done = threading.Event()

        def other_sync() -> None:
            with fleet.node("n_luis_mac") as again:
                again.sync()
            done.set()

        with a.log.locked():
            thread = threading.Thread(target=other_sync)
            thread.start()
            assert not done.wait(1.0)  # waits for the lock
        thread.join(30)
        assert done.is_set()


def test_invalid_events_stay_local_and_pending_ones_wait(fleet: Fleet, tmp_path: Path) -> None:
    with fleet.node("n_luis_mac") as a, fleet.node("n_ana_mac") as b:
        (session,) = emit_work(a, fleet.task, "claude-code", 0)
        data = {"session": session, "anchors": [], "note": "to tamper with"}
        forged = a.emitter.build("step.recorded", a.emitter.agent_actor("claude-code"), data)
        tampered = {
            **forged,
            "data": {**forged["data"], "anchors": [{"kind": "repo", "repo": "x/y"}]},
        }
        assert a.submit(tampered).status is Status.INVALID
        # B receives A's step before A's session: pending until sync brings the parent.
        step = a.emitter.build(
            "step.recorded",
            a.emitter.agent_actor("claude-code"),
            {"session": session, "anchors": []},
        )
        assert b.submit(step).status is Status.PENDING
        a.sync()
        files = remote_files(fleet, tmp_path)
        assert event_path(session) in files
        assert event_path(tampered["id"]) not in files
        b.sync()
        stored = b.store.get(step["id"])
        assert stored is not None and stored.status is Status.VALID
        assert event_path(step["id"]) in remote_files(fleet, tmp_path)
        a.sync()
        assert a.state().to_json() == b.state().to_json()


def test_sync_with_an_unreachable_remote_is_a_sync_error(fleet: Fleet, tmp_path: Path) -> None:
    with fleet.node("n_luis_mac") as a:
        git(a.log.path, "remote", "set-url", "origin", str(tmp_path / "missing.git"))
        with pytest.raises(SyncError, match="missing.git"):
            a.sync()


# -- idle rounds (docs/decisions/0186) ---------------------------------------------

NETWORK = {"ls-remote", "fetch", "pull", "push", "clone"}


def git_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The git subcommands the sync and content rounds run, recorded."""
    import agatha_node.content as content_module
    import agatha_node.sync as sync_module

    calls: list[str] = []
    for module in (sync_module, content_module):
        real: Callable[..., str] = module.git

        def recorded(
            cwd: Path | str, *args: str, _real: Callable[..., str] = real, **kw: Any
        ) -> str:
            calls.append(next(a for a in args if not a.startswith("-") and "=" not in a))
            return _real(cwd, *args, **kw)

        monkeypatch.setattr(module, "git", recorded)
    return calls


def test_an_idle_round_runs_one_ls_remote_and_writes_nothing(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    with fleet.node("n_luis_mac") as a:
        a.sync()
        a.sync()  # the content round records what it ended with
        calls = git_calls(monkeypatch)
        refreshed: list[int] = []
        monkeypatch.setattr(TeamNode, "refresh", lambda self: refreshed.append(1))
        head = a.log.head()
        result = a.sync()
        assert [c for c in calls if c in NETWORK] == ["ls-remote"]
        assert result.attempts == 0 and result.exported == 0 and result.imported_total == 0
        assert result.content is not None and not result.content.pushed
        assert "commit" not in calls and "add" not in calls and refreshed == []
        assert a.log.head() == head


def test_a_round_after_an_idle_one_still_sends_and_receives(fleet: Fleet, tmp_path: Path) -> None:
    with fleet.node("n_luis_mac") as a, fleet.node("n_ana_mac") as b:
        for node in (a, a, b, b):
            node.sync()
        mine = emit_work(a, fleet.task, "claude-code", 1)
        assert a.sync().exported == len(mine)  # a new event ends the early exit
        theirs = emit_work(b, fleet.task, "codex", 1)
        b.sync()
        assert a.sync().imported_total == len(theirs)  # so does a moved remote
        assert a.state().to_json() == b.state().to_json()
        assert {event_path(i) for i in mine + theirs} <= remote_files(fleet, tmp_path)


def test_an_event_stored_while_exporting_is_exported_next_round(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import agatha_node.sync as sync_module

    with fleet.node("n_luis_mac") as a:
        a.sync()
        late: list[str] = []
        real = sync_module.export_events

        def export_then_emit(store, repo, conn):  # type: ignore[no-untyped-def]
            written = real(store, repo, conn)
            if not late:
                late.extend(emit_work(a, fleet.task, "claude-code", 0))
            return written

        monkeypatch.setattr(sync_module, "export_events", export_then_emit)
        emit_work(a, fleet.task, "codex", 0)
        a.sync()
        monkeypatch.setattr(sync_module, "export_events", real)
        assert a.sync().exported == 1
        assert event_path(late[0]) in remote_files(fleet, tmp_path)


def test_git_output_past_the_bound_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import agatha_node.gitcmd as gitcmd

    assert gitcmd.git(tmp_path, "--version").startswith("git version")
    monkeypatch.setattr(gitcmd, "MAX_OUTPUT", 4)
    with pytest.raises(GitError, match="over 4"):
        gitcmd.git(tmp_path, "--version")
