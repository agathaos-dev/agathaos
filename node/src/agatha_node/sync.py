"""Team log sync over git (docs/specs/02-node.md, "Sync over git").

The team log is a git repository with one file per event at
`events/<aa>/<hex>.json` (spec section 9). Files are never modified or deleted,
so pulls never conflict. A sync round holds the clone's lock (`log.lock` next to
it), so one process at a time writes the clone (docs/decisions/0158):

0. recover a round cut between `git add` and `git commit`: commit the event
   files left staged or untracked that this node verifies; stop, naming them,
   on any other change in the clone;
1. `git pull --rebase` (skipped while the remote has no `main` yet, or has the
   clone's HEAD);
2. import every file not imported before: the file name must equal the id of
   its content, otherwise it is reported as misnamed and not imported; the
   store checks and keeps every imported event, valid, pending or invalid;
3. write stored valid events missing from the clone, commit
   `agatha: N events from <node>` and push; on a rejected push, repeat from 1.

A round first reads the remote's branches with one `git ls-remote` and stops
there when the remote has the clone's HEAD and the store has not changed since a
round that ended at that HEAD (`node_sync_marks`): an idle round costs one ssh
round trip and no write (docs/decisions/0186).

Pending events stay local until they become valid, and invalid events are never
pushed: they remain stored and listed in the local store (docs/decisions/0031).
"""

from __future__ import annotations

import fcntl
import json
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from agatha_core.canonical import FormatError, parse_json
from agatha_core.ids import compute_id, event_file_bytes, event_path
from agatha_core.sqldb import Database
from agatha_core.store import LogStore
from agatha_core.validate import Status

from agatha_node.gitcmd import GitError, git, node_identity

if TYPE_CHECKING:
    from agatha_node.content import ContentSync

BRANCH = "main"
CONTENT_BRANCH = "content"  # separable content (agatha_node.content)
REMOTE_BRANCHES = (BRANCH, CONTENT_BRANCH)
MAX_ATTEMPTS = 5

_NODE_SCHEMA = """
CREATE TABLE IF NOT EXISTS node_log_files (path TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS node_sync_marks (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
SYNCED_MARK = "synced"  # the store's stamp and the clone's HEAD a round ended with


class SyncError(Exception):
    """The log could not be synced (git failure or repeated push rejection)."""


@dataclass
class SyncResult:
    imported: Counter[str] = field(default_factory=Counter)  # new rows by status
    exported: int = 0
    recovered: int = 0  # event files a cut round left uncommitted, committed now
    attempts: int = 0
    misnamed: list[str] = field(default_factory=list)
    content: ContentSync | None = None  # the separable content round, when run

    @property
    def imported_total(self) -> int:
        return sum(self.imported.values())


class LogRepo:
    """The node's clone of a team log repository."""

    def __init__(self, path: Path, remote: str, node: str) -> None:
        self.path = path
        self.remote = remote
        self.node = node
        # The remote's branches as the last `probe` read them; None: read them again.
        self._heads: dict[str, str] | None = None

    def git(self, *args: str) -> str:
        return git(self.path, *args)

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Hold the clone's lock: one writer at a time across processes (CLI and serve)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path.parent / f"{self.path.name}.lock", "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def ensure(self) -> None:
        """Clone the remote (it may be empty) unless the clone exists."""
        if (self.path / ".git").exists():
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        git(self.path.parent, "clone", "--quiet", self.remote, self.path.name)
        self.git("symbolic-ref", "HEAD", f"refs/heads/{BRANCH}")

    def probe(self) -> dict[str, str]:
        """The remote's log and content branches (branch -> commit), by one `ls-remote`;
        kept until `forget_remote`."""
        if self._heads is None:
            out = self.git("ls-remote", "origin", *(f"refs/heads/{b}" for b in REMOTE_BRANCHES))
            heads: dict[str, str] = {}
            for line in out.splitlines():
                sha, _, ref = line.partition("\t")
                if ref.startswith("refs/heads/"):
                    heads[ref.removeprefix("refs/heads/")] = sha.strip()
            self._heads = heads
        return self._heads

    def forget_remote(self) -> None:
        """The remote may have moved (a push rejected): `probe` reads it again."""
        self._heads = None

    def pushed(self, branch: str, commit: str | None) -> None:
        """This node just pushed `commit` to `branch`: what `probe` read is still known."""
        if self._heads is not None and commit is not None:
            self._heads[branch] = commit

    def remote_head(self, branch: str = BRANCH) -> str | None:
        return self.probe().get(branch)

    def remote_has_branch(self) -> bool:
        return self.remote_head() is not None

    def head(self) -> str | None:
        """The clone's HEAD commit, None before its first."""
        try:
            return self.git("rev-parse", "--verify", "--quiet", "HEAD^{commit}").strip() or None
        except GitError:
            return None

    def _tracking(self) -> str | None:
        try:
            out = self.git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{BRANCH}")
        except GitError:
            return None
        return out.strip() or None

    def pull(self) -> None:
        remote = self.remote_head()
        if remote is None or remote == self.head():
            return
        try:
            self.git(*node_identity(self.node), "pull", "--rebase", "--quiet", "origin", BRANCH)
        except GitError:
            if (self.path / ".git" / "rebase-merge").exists() or (
                self.path / ".git" / "rebase-apply"
            ).exists():
                self.git("rebase", "--abort")
            raise

    def event_files(self) -> list[str]:
        """Paths, relative to the clone, of the files under `events/`."""
        root = self.path / "events"
        if not root.exists():
            return []
        return sorted(str(p.relative_to(self.path)) for p in root.glob("*/*") if p.is_file())

    def write(self, rel_path: str, content: bytes) -> None:
        target = self.path / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

    def changes(self) -> list[tuple[str, str]]:
        """`(XY, path)` of every change in the clone: staged, unstaged or untracked."""
        out = self.git("status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
        return [(entry[:2], entry[3:]) for entry in out.split("\0") if entry]

    def commit(self, paths: list[str]) -> bool:
        """Commit these files under events/; False when there is nothing to commit."""
        if not paths:
            return False
        git(
            self.path,
            "add",
            "--pathspec-from-file=-",
            "--pathspec-file-nul",
            input_text="\0".join(paths),
        )
        if not self.git("diff", "--cached", "--name-only", "--", "events").strip():
            return False
        message = f"agatha: {len(paths)} events from {self.node}"
        self.git(*node_identity(self.node), "commit", "--quiet", "-m", message)
        return True

    def ahead(self) -> bool:
        """Local commits not on the remote's main (or any commit if it has none)."""
        if not self.has_commits():
            return False
        remote = self.remote_head()
        if remote is None:
            return True
        if remote == self.head():
            return False
        if self._tracking() != remote:
            self.git("fetch", "--quiet", "origin", BRANCH)
        return bool(self.git("rev-list", f"origin/{BRANCH}..HEAD").strip())

    def has_commits(self) -> bool:
        return self.head() is not None

    def push(self) -> bool:
        """Push main; False when the remote rejects it (someone pushed first)."""
        try:
            self.git("push", "--quiet", "origin", f"HEAD:refs/heads/{BRANCH}")
        except GitError as exc:
            self.forget_remote()
            text = exc.stderr.lower()
            if "rejected" in text or "fetch first" in text or "non-fast-forward" in text:
                return False
            raise
        self.pushed(BRANCH, self.head())
        return True


def remote_is_empty(remote: str, cwd: Path) -> bool:
    """True when the remote has no `main` yet: a new team's log can start there."""
    try:
        return not git(cwd, "ls-remote", remote, f"refs/heads/{BRANCH}").strip()
    except GitError as exc:
        raise SyncError(f"cannot read the log remote {remote}: {exc}") from exc


def _ensure_tables(db: Database) -> None:
    db.script(_NODE_SCHEMA)


def _synced_mark(db: Database) -> str | None:
    """The mark of the last round; None before one (no table yet: an idle round
    creates none, docs/decisions/0186)."""
    try:
        rows = db.query("SELECT value FROM node_sync_marks WHERE name = ?", (SYNCED_MARK,))
    except Exception:
        return None
    return str(rows[0][0]) if rows else None


def _mark_synced(db: Database, value: str) -> None:
    with db.transaction():
        db.execute(
            "INSERT INTO node_sync_marks (name, value) VALUES (?, ?) "
            "ON CONFLICT (name) DO UPDATE SET value = excluded.value",
            (SYNCED_MARK, value),
        )


def _mark_of(stamp: tuple[int, ...], head: str | None) -> str:
    return json.dumps([list(stamp), head])


def _known_paths(db: Database) -> set[str]:
    return {row[0] for row in db.query("SELECT path FROM node_log_files")}


def _mark(db: Database, paths: list[str]) -> None:
    with db.transaction():
        db.executemany(
            "INSERT INTO node_log_files (path) VALUES (?) ON CONFLICT DO NOTHING",
            [(p,) for p in paths],
        )


def file_id(content: bytes) -> str | None:
    """The id of the event in a log file, or None when it is not an event."""
    try:
        event = parse_json(content)
        return compute_id(event) if isinstance(event, dict) else None
    except (FormatError, TypeError):
        return None


def import_files(store: LogStore, repo: LogRepo, result: SyncResult, conn: Database) -> None:
    """Append every not-yet-imported log file whose name matches its id.

    `conn` holds the node's marks of imported files, next to the events.
    """
    known = _known_paths(conn)
    seen: list[str] = []
    for rel in repo.event_files():
        if rel in known:
            continue
        content = (repo.path / rel).read_bytes()
        event_id = file_id(content)
        if event_id is None or event_path(event_id) != rel:
            if rel not in result.misnamed:
                result.misnamed.append(rel)
            continue
        appended = store.append(content)
        if not appended.duplicate:
            result.imported[appended.status.value] += 1
        seen.append(rel)
    _mark(conn, seen)


def recover(store: LogStore, repo: LogRepo) -> int:
    """Commit event files a cut round left staged or untracked; return how many.

    A file is committed only when it is exactly what this node would write for a
    valid event: named after its id, with the bytes of the stored valid event.
    Any other change stops the sync, naming the files; nothing is reverted.
    """
    changes = repo.changes()
    if not changes:
        return 0
    ours: list[str] = []
    unknown: list[str] = []
    for status, rel in changes:
        if status in ("A ", "??") and _verified(store, repo, rel):
            ours.append(rel)
        else:
            unknown.append(f"{status.strip()} {rel}")
    if unknown:
        raise SyncError(
            f"the log clone {repo.path} has changes this node did not make; "
            f"resolve them by hand, then sync again: {', '.join(unknown)}"
        )
    repo.commit(ours)
    return len(ours)


def _verified(store: LogStore, repo: LogRepo, rel: str) -> bool:
    if not rel.startswith("events/"):
        return False
    content = (repo.path / rel).read_bytes()
    event_id = file_id(content)
    if event_id is None or event_path(event_id) != rel:
        return False
    store.append(content)  # a duplicate when the node wrote it: nothing changes
    stored = store.get(event_id)
    return (
        stored is not None
        and stored.status is Status.VALID
        and stored.event is not None
        and event_file_bytes(stored.event) == content
    )


def export_events(store: LogStore, repo: LogRepo, conn: Database) -> list[str]:
    """Write stored valid events that the clone lacks; return their paths."""
    on_disk = set(repo.event_files())
    written: list[str] = []
    for row in store.rows(Status.VALID):
        assert row.id is not None and row.event is not None
        rel = event_path(row.id)
        if rel in on_disk:
            continue
        repo.write(rel, event_file_bytes(row.event))
        written.append(rel)
    _mark(conn, written)
    return written


def sync(store: LogStore, repo: LogRepo, conn: Database) -> SyncResult:
    """Recover, pull, import, export, commit and push, retrying when the push is rejected.

    The caller holds `repo.locked()` (TeamNode.sync does).
    """
    result = SyncResult()
    try:
        repo.ensure()
        result.recovered = recover(store, repo)
        repo.forget_remote()
        mark = _synced_mark(conn)
        if not result.recovered and mark is not None:
            head = repo.head()
            if mark == _mark_of(store.stamp(), head) and repo.remote_head() == head:
                return result  # nothing new on either side (docs/decisions/0186)
        _ensure_tables(conn)
        for attempt in range(1, MAX_ATTEMPTS + 1):
            result.attempts = attempt
            repo.pull()
            import_files(store, repo, result, conn)
            # Taken before the export: an event stored during it changes the stamp, so
            # the next round does not stop early without exporting it.
            stamp = store.stamp()
            written = export_events(store, repo, conn)
            result.exported += len(written)
            pending_commit = repo.commit(written)
            if not pending_commit and not repo.ahead():
                _mark_synced(conn, _mark_of(stamp, repo.head()))
                return result
            if repo.push():
                _mark_synced(conn, _mark_of(stamp, repo.head()))
                return result
    except GitError as exc:
        raise SyncError(str(exc)) from exc
    raise SyncError(f"push rejected {MAX_ATTEMPTS} times; try `agatha sync` again")
