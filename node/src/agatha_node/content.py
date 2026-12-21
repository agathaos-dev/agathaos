"""Separable content on this node: session summaries, raw SARIF, briefs and rationale
(decisions 0047, 0083, 0108).

Formats are `agatha_core.content`'s (spec sections 3 and 10). This module keeps
the local copy of the team log's `content` branch, picks or creates the scope
key of an initiative (or of the team), wraps it for every reader's encryption
key, seals and opens content (session summaries, raw SARIF logs, task and
initiative briefs, decision rationale), applies `content.suppressed` and syncs
the branch:

    <home>/teams/<team>/content/scopes/<key_scope>/blobs/<hex of SHA-256(blob)>
    <home>/teams/<team>/content/scopes/<key_scope>/wraps/<recipient key id>.json

Readers, keys and suppressed scopes come from the projection; public keys from
the events that registered them. Nothing here recomputes state (CLAUDE.md,
invariant 1). A scope key is never stored unwrapped: deleting a scope's wrap
records removes the key from this node.

The `content` branch has no history: every change replaces it with one commit
without parents, pushed with a lease on the commit it replaces. Merging is a
union minus suppressed scopes, malformed paths, blobs that do not match their
name and wrap records that do not verify; of two records at one path, the one
whose file has the smaller SHA-256 stays.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from agatha_core import content as core
from agatha_core.canonical import FormatError, parse_json
from agatha_core.encoding import b64url_decode
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from agatha_node.config import encryption_key_id_for
from agatha_node.gitcmd import GitError, git, git_bytes, node_identity
from agatha_node.sync import CONTENT_BRANCH, LogRepo, SyncError

if TYPE_CHECKING:
    from agatha_node.team import TeamNode

READER_ROLES = frozenset({"admin", "decider", "dev", "observer"})
SUMMARY_KIND = "session.summary"
SUMMARY_TRACE_LEVELS = (2, 3)
MAX_BLOBS_PER_KEY = 2**20
BRANCH = CONTENT_BRANCH
SYNCED = ".synced"  # what the last content round ended with (`content_unchanged`)
MAX_ATTEMPTS = 5
PURGED = ".purged"  # suppressed scopes already removed from this node's log clone
_PATH = re.compile(
    r"scopes/(ks_[0-9a-f]{32})/(?:blobs/(?P<blob>[0-9a-f]{64})|wraps/(?P<wrap>[A-Za-z0-9_.-]{1,128})\.json)"
)


class ContentNotRecorded(Exception):
    """The content (a summary, a raw SARIF log) was not recorded; the message says why."""


@dataclass(frozen=True)
class Key:
    """A registered key as the projection sees it, with its public key bytes."""

    key_id: str
    person: str
    key_class: str
    node: str | None
    public_key: bytes
    revoked: bool


def registered_keys(node: TeamNode, doc: Mapping[str, Any]) -> dict[str, Key]:
    """Node and encryption keys of the projection, public keys read from their events."""
    keys: dict[str, Key] = {}
    for key_id, found in doc["keys"].items():
        if found["key_class"] not in ("node", "encryption"):
            continue
        stored = node.store.get(found["registered_by"])
        if stored is None or stored.event is None:
            continue
        public = b64url_decode(stored.event["data"]["public_key"])
        keys[key_id] = Key(
            key_id,
            found["person"],
            found["key_class"],
            found.get("node"),
            public,
            "revoked_by" in found,
        )
    return keys


def readers(doc: Mapping[str, Any], scope: str) -> set[str]:
    """Persons holding a reader role in the team scope or in `scope`."""
    found = set()
    for person, scopes in doc["roles"].items():
        held = set(scopes.get("team", ())) | set(scopes.get(scope, ()))
        if held & READER_ROLES:
            found.add(person)
    return found


def blob_path_of(content_doc: Mapping[str, Any]) -> str:
    return core.blob_path(str(content_doc["key_scope"]), str(content_doc["hash"]))


def parse_path(rel: str) -> tuple[str, str, str] | None:
    """(key scope, `blob` or `wrap`, name) of a path in the layout, else None."""
    match = _PATH.fullmatch(rel)
    if match is None:
        return None
    if match["blob"] is not None:
        return match[1], "blob", match["blob"]
    return match[1], "wrap", match["wrap"]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ContentStore:
    """The local copy of the `content` branch."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def files(self) -> dict[str, bytes]:
        scopes = self.root / "scopes"
        if not scopes.exists():
            return {}
        found = {}
        for path in sorted(scopes.glob("*/*/*")):
            rel = path.relative_to(self.root).as_posix()
            if path.is_file() and parse_path(rel) is not None:
                found[rel] = path.read_bytes()
        return found

    def listing(self) -> list[tuple[str, int, int]]:
        """`(path, size, mtime_ns)` of the files `files` reads, without reading them."""
        scopes = self.root / "scopes"
        if not scopes.exists():
            return []
        found = []
        for path in sorted(scopes.glob("*/*/*")):
            rel = path.relative_to(self.root).as_posix()
            if path.is_file() and parse_path(rel) is not None:
                stat = path.stat()
                found.append((rel, stat.st_size, stat.st_mtime_ns))
        return found

    def scopes(self) -> list[str]:
        scopes = self.root / "scopes"
        if not scopes.exists():
            return []
        return sorted(p.name for p in scopes.iterdir() if core.is_key_scope(p.name))

    def read(self, rel: str) -> bytes | None:
        path = self.root / rel
        return path.read_bytes() if path.is_file() else None

    def write(self, rel: str, data: bytes) -> None:
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
        tmp.write_bytes(data)
        tmp.replace(target)

    def remove_scope(self, key_scope: str) -> None:
        shutil.rmtree(self.root / "scopes" / key_scope, ignore_errors=True)

    def remove_blob(self, content_doc: Mapping[str, Any]) -> None:
        """Delete the local ciphertext of a discarded draft's content (a copy already on
        the branch comes back at the next sync, unreferenced and unreadable to others)."""
        (self.root / blob_path_of(content_doc)).unlink(missing_ok=True)

    def apply(self, files: Mapping[str, bytes], seen: Mapping[str, bytes]) -> None:
        """Write `files`; delete what was in `seen` (a snapshot) and is not in `files`.

        Files written since the snapshot (a summary sealed by another process)
        are kept for the next round.
        """
        for rel, data in files.items():
            if seen.get(rel) != data:
                self.write(rel, data)
        emptied = set()
        for rel in seen.keys() - files.keys():
            (self.root / rel).unlink(missing_ok=True)
            emptied.add(rel.split("/")[1])
        for key_scope in emptied:
            if not any(p.is_file() for p in (self.root / "scopes" / key_scope).rglob("*")):
                self.remove_scope(key_scope)

    def wraps(self, key_scope: str) -> dict[str, bytes]:
        folder = self.root / "scopes" / key_scope / "wraps"
        if not folder.exists():
            return {}
        return {
            f"scopes/{key_scope}/wraps/{p.name}": p.read_bytes()
            for p in sorted(folder.glob("*.json"))
        }

    def blob_count(self, key_scope: str) -> int:
        folder = self.root / "scopes" / key_scope / "blobs"
        return len(list(folder.iterdir())) if folder.exists() else 0


@dataclass
class ContentSync:
    """What a content round did."""

    pushed: bool = False
    wrapped: int = 0
    removed: list[str] = field(default_factory=list)
    attempts: int = 0


# Scope keys this node opened, per content folder, scope key and recipient, with the log
# state, the wrap record's bytes and the private key they were opened with: a request
# verifies and unwraps a record again only when one of them changed
# (docs/decisions/0184).
_opened_keys: dict[tuple[str, str, str], tuple[tuple[Any, ...], bytes, bytes, bytes]] = {}
_opened_keys_lock = threading.Lock()
_OPENED_KEYS_MAX = 1024


class Content:
    """Separable content of one team on this node, against one projection."""

    def __init__(self, node: TeamNode, doc: Mapping[str, Any]) -> None:
        from agatha_node.team import head_of, of_head

        self.node = node
        self.doc = doc
        self.team = node.team
        self.store = ContentStore(node.home.content_dir(node.team))
        # Read from the registering events once per log state (docs/decisions/0184).
        self.keys = dict(of_head(node, doc, "registered_keys", None, self._registered_keys))
        self._head = head_of(node, doc)
        self.suppressed = set(doc["suppressed_scopes"])
        self.my_key_id = encryption_key_id_for(node.config.node)
        self.private = node.home.encryption_key(node.config, node.organization)

    def _registered_keys(self) -> dict[str, Key]:
        return registered_keys(self.node, self.doc)

    # -- keys and trust -----------------------------------------------------------

    def can_write(self) -> bool:
        """This node's encryption key exists and is registered, unrevoked, for it."""
        mine = self.keys.get(self.my_key_id)
        return (
            self.private is not None
            and mine is not None
            and mine.key_class == "encryption"
            and not mine.revoked
            and mine.node == self.node.config.node
            and mine.public_key == self.private.public_key().public_bytes_raw()
        )

    def reader_keys(self, scope: str) -> dict[str, Key]:
        allowed = readers(self.doc, scope)
        return {
            k: key
            for k, key in self.keys.items()
            if key.key_class == "encryption" and not key.revoked and key.person in allowed
        }

    def _signed(self, record: Mapping[str, Any], current: bool) -> bool:
        """Signed by a registered node key; `current`: unrevoked and of a reader now."""
        key = self.keys.get(record["signature"]["key"])
        if key is None or key.key_class != "node":
            return False
        if current and (key.revoked or key.person not in readers(self.doc, record["scope"])):
            return False
        return core.verify_wrap_record(record, Ed25519PublicKey.from_public_bytes(key.public_key))

    def record(self, rel: str, raw: bytes) -> dict[str, Any] | None:
        """The wrap record stored at `rel`, if well formed, at its path and signed."""
        try:
            record = parse_json(raw)
        except FormatError:
            return None
        if not core.is_wrap_record(record) or core.record_file_bytes(record) != raw:
            return None
        if record["team"] != self.team:
            return None
        if core.wrap_path(record["key_scope"], record["recipient"]) != rel:
            return None
        return record if self._signed(record, current=False) else None

    def records(self, key_scope: str) -> list[dict[str, Any]]:
        found = (self.record(rel, raw) for rel, raw in self.store.wraps(key_scope).items())
        return [r for r in found if r is not None]

    def open_key(self, key_scope: str) -> bytes | None:
        """The scope key, from this node's wrap record."""
        if self.private is None or key_scope in self.suppressed:
            return None
        rel = core.wrap_path(key_scope, self.my_key_id)
        raw = self.store.read(rel)
        if raw is None:
            return None
        mine = self.private.public_key().public_bytes_raw()
        where = (str(self.store.root), key_scope, self.my_key_id)
        with _opened_keys_lock:
            known = _opened_keys.get(where)
        if known is not None and known[:3] == (self._head, raw, mine):
            return known[3]
        record = self.record(rel, raw)
        if record is None:
            return None
        try:
            key = core.open_wrap_record(record, self.private)
        except core.ContentError:
            return None
        if self._head is not None:
            with _opened_keys_lock:
                _opened_keys[where] = (self._head, raw, mine, key)
                while len(_opened_keys) > _OPENED_KEYS_MAX:
                    del _opened_keys[next(iter(_opened_keys))]
        return key

    def usable_key(self, scope: str) -> tuple[str, bytes] | None:
        """A key of `scope` for new content: every record current, readable here."""
        for key_scope in self.store.scopes():
            if key_scope in self.suppressed:
                continue
            records = self.records(key_scope)
            if not records or any(r["scope"] != scope for r in records):
                continue
            current = self.reader_keys(scope)
            if not all(
                self._signed(r, current=True) and r["recipient"] in current for r in records
            ):
                continue
            if self.store.blob_count(key_scope) >= MAX_BLOBS_PER_KEY:
                continue
            key = self.open_key(key_scope)
            if key is not None:
                return key_scope, key
        return None

    def _wrap(self, scope: str, key_scope: str, key: bytes, recipient: Key) -> None:
        record = core.make_wrap_record(
            self.team,
            scope,
            key_scope,
            recipient.key_id,
            recipient.public_key,
            key,
            self.node.home.private_key(self.node.config, self.node.organization),
            self.node.config.key,
        )
        self.store.write(
            core.wrap_path(key_scope, recipient.key_id), core.record_file_bytes(record)
        )

    def create_key(self, scope: str) -> tuple[str, bytes]:
        """A new scope key of `scope`, wrapped for every reader's encryption key."""
        key_scope, key = core.new_key_scope(), core.new_scope_key()
        for recipient in self.reader_keys(scope).values():
            self._wrap(scope, key_scope, key, recipient)
        return key_scope, key

    def wrap_missing(self) -> int:
        """Wrap every key this node can open for the readers that lack a record."""
        wrapped = 0
        for key_scope in self.store.scopes():
            records = self.records(key_scope)
            scopes = {r["scope"] for r in records}
            if key_scope in self.suppressed or len(scopes) != 1:
                continue
            scope = scopes.pop()
            mine = [r for r in records if r["recipient"] == self.my_key_id]
            if not mine or not self._signed(mine[0], current=True):
                continue
            key = self.open_key(key_scope)
            if key is None:
                continue
            have = {r["recipient"] for r in records}
            for key_id, recipient in self.reader_keys(scope).items():
                if key_id not in have:
                    self._wrap(scope, key_scope, key, recipient)
                    wrapped += 1
        return wrapped

    # -- sealing and opening ----------------------------------------------------------

    def seal(self, scope: str, plaintext: Mapping[str, Any]) -> dict[str, str]:
        """Encrypt a plaintext of `scope` (`team` or an initiative id) with a scope key of
        it; the event's `content`. Raises ContentNotRecorded saying why not."""
        if not self.can_write():
            raise ContentNotRecorded(
                "this node has no registered encryption key; run "
                "`agatha key register --encryption` and sign it with your passkey"
            )
        if self.node.team_config.person not in readers(self.doc, scope):
            where = "the team" if scope == "team" else "this task's initiative"
            raise ContentNotRecorded(f"you hold no reader role in {where}")
        key_scope, key = self.usable_key(scope) or self.create_key(scope)
        try:
            blob, fields = core.encrypt(key, self.team, key_scope, plaintext)
        except core.ContentError as exc:
            raise ContentNotRecorded(str(exc)) from exc
        self.store.write(core.blob_path(key_scope, fields["hash"]), blob)
        return fields

    def open(self, fields: Mapping[str, Any]) -> dict[str, Any]:
        """An event's `content` as this node can read it: `{"state": "available",
        "plaintext": ...}`, `{"state": "suppressed"}` or `{"state": "unavailable",
        "reason": "no_key" | "no_ciphertext" | "invalid"}`."""
        key_scope = str(fields["key_scope"])
        if key_scope in self.suppressed:
            return {"state": "suppressed"}
        key = self.open_key(key_scope)
        if key is None:
            return {"state": "unavailable", "reason": "no_key"}
        blob = self.store.read(blob_path_of(fields))
        if blob is None:
            return {"state": "unavailable", "reason": "no_ciphertext"}
        try:
            plain = core.decrypt(key, self.team, fields, blob)
        except core.ContentError:
            return {"state": "unavailable", "reason": "invalid"}
        return {"state": "available", "plaintext": plain}

    def text(self, fields: Mapping[str, Any], kind: str) -> dict[str, Any]:
        """Content of a plaintext `kind` with a `text` (a brief, a rationale) as this node
        can read it: `{"state": "available", "kind", "text"}`, else the `state` of `open`
        with its `reason`. A plaintext of another kind is ignored (SPEC section 3):
        `unavailable`, reason `kind`."""
        opened = self.open(fields)
        if opened["state"] != "available":
            return {"kind": kind, **opened}
        plain = opened["plaintext"]
        if plain.get("kind") != kind or not isinstance(plain.get("text"), str):
            return {"kind": kind, "state": "unavailable", "reason": "kind"}
        return {"kind": kind, "state": "available", "text": plain["text"]}

    def scope_of(self, key_scope: str) -> str | None:
        """The scope (`team` or an initiative id) whose key `key_scope` is, from its wrap
        records; None when they disagree or there are none."""
        scopes = {r["scope"] for r in self.records(key_scope)}
        return str(scopes.pop()) if len(scopes) == 1 else None

    # -- summaries ----------------------------------------------------------------

    def seal_summary(self, session_id: str, text: str) -> dict[str, str]:
        """Encrypt a (redacted) summary of a session; the `content` of its session.ended."""
        found = self.doc["sessions"].get(session_id)
        if found is None:
            raise ContentNotRecorded(f"no session {session_id} in this node's log")
        if found["trace_level"] not in SUMMARY_TRACE_LEVELS:
            raise ContentNotRecorded(f"trace level {found['trace_level']} records no free text")
        scope = str(self.doc["tasks"][found["task"]]["initiative"])
        return self.seal(scope, {"kind": SUMMARY_KIND, "text": text})

    def summary(self, session_doc: Mapping[str, Any]) -> dict[str, str] | None:
        """The summary of a session as this node can read it; None without one."""
        summary = session_doc.get("content")
        if summary is None:
            return None
        if summary.get("suppressed"):
            return {"state": "suppressed"}
        ended = self.node.store.get(str(session_doc["ended_by"]))
        assert ended is not None and ended.event is not None
        opened = self.open(ended.event["content"])
        if opened["state"] != "available":
            return opened
        return {"state": "available", "text": str(opened["plaintext"].get("text", ""))}

    # -- suppression and status ------------------------------------------------------

    def remove_suppressed(self) -> list[str]:
        removed = [s for s in self.store.scopes() if s in self.suppressed]
        for key_scope in removed:
            self.store.remove_scope(key_scope)
        return removed

    def status(self) -> list[dict[str, Any]]:
        rows = []
        for key_scope in self.store.scopes():
            records = self.records(key_scope)
            rows.append(
                {
                    "key_scope": key_scope,
                    "scope": records[0]["scope"] if records else "?",
                    "blobs": self.store.blob_count(key_scope),
                    "wraps": len(self.store.wraps(key_scope)),
                    "readable": self.open_key(key_scope) is not None,
                    "suppressed": key_scope in self.suppressed,
                }
            )
        return rows

    # -- the `content` branch ------------------------------------------------------------

    def merge(self, *sources: Mapping[str, bytes]) -> dict[str, bytes]:
        merged: dict[str, bytes] = {}
        for files in sources:
            for rel, data in sorted(files.items()):
                parsed = parse_path(rel)
                if parsed is None or parsed[0] in self.suppressed:
                    continue
                key_scope, kind, name = parsed
                if kind == "blob" and _sha(data) != name:
                    continue
                if kind == "wrap" and self.record(rel, data) is None:
                    continue
                if rel not in merged or _sha(data) < _sha(merged[rel]):
                    merged[rel] = data
        return merged

    def sync_branch(self, repo: LogRepo) -> ContentSync:
        """Merge the local store with the remote branch; push when they differ."""
        result = ContentSync(removed=self.remove_suppressed())
        for attempt in range(1, MAX_ATTEMPTS + 1):
            result.attempts = attempt
            remote_sha = _fetch(repo)
            remote = _read_tree(repo, remote_sha) if remote_sha else {}
            local = self.store.files()
            self.store.apply(self.merge(local, remote), seen=local)
            result.wrapped += self.wrap_missing()
            merged = self.store.files()
            if merged == remote and (remote_sha is not None or not merged):
                break
            if _push(repo, _commit(repo, self.store, merged), remote_sha):
                result.pushed = True
                break
        else:
            raise SyncError(f"content push rejected {MAX_ATTEMPTS} times; try `agatha sync` again")
        self._purge_clone(repo)
        return result

    def _purge_clone(self, repo: LogRepo) -> None:
        """Once per suppression: drop old branch commits from this node's log clone."""
        marker = self.store.root / PURGED
        try:
            done = set(json.loads(marker.read_text()))
        except (OSError, ValueError):
            done = set()
        if self.suppressed <= done:
            return
        repo.git("reflog", "expire", "--expire=now", "--expire-unreachable=now", "--all")
        repo.git("gc", "--quiet", "--prune=now")
        self.store.write(PURGED, json.dumps(sorted(self.suppressed | done)).encode())


def _fetch(repo: LogRepo) -> str | None:
    remote = repo.remote_head(BRANCH)
    if remote is None:
        return None
    try:
        local = repo.git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{BRANCH}")
    except GitError:
        local = ""
    if local.strip() == remote:
        return remote
    repo.git("fetch", "--quiet", "origin", f"+refs/heads/{BRANCH}:refs/remotes/origin/{BRANCH}")
    return repo.git("rev-parse", f"refs/remotes/origin/{BRANCH}").strip()


def _read_tree(repo: LogRepo, commit: str) -> dict[str, bytes]:
    listing = repo.git("ls-tree", "-r", "-z", "--full-tree", commit)
    wanted: list[tuple[str, str]] = []
    for entry in listing.split("\0"):
        if not entry:
            continue
        meta, rel = entry.split("\t", 1)
        _, kind, sha = meta.split()
        if kind == "blob" and parse_path(rel) is not None:
            wanted.append((rel, sha))
    if not wanted:
        return {}
    out = git_bytes(
        repo.path, "cat-file", "--batch", input_bytes="".join(f"{s}\n" for _, s in wanted).encode()
    )
    files: dict[str, bytes] = {}
    pos = 0
    for rel, _ in wanted:
        header_end = out.index(b"\n", pos)
        size = int(out[pos:header_end].split()[2])
        start = header_end + 1
        files[rel] = out[start : start + size]
        pos = start + size + 1
    return files


def _commit(repo: LogRepo, store: ContentStore, files: Mapping[str, bytes]) -> str:
    """A parentless commit whose tree is `files` (as written in the store)."""
    index = repo.path / ".git" / f"agatha-content-index-{secrets.token_hex(4)}"
    env = {"GIT_INDEX_FILE": str(index)}
    try:
        names = sorted(files)
        if names:
            paths = "".join(f"{store.root / rel}\n" for rel in names)
            shas = git(repo.path, "hash-object", "-w", "--stdin-paths", input_text=paths).split()
            entries = "".join(
                f"100644 {sha}\t{rel}\n" for sha, rel in zip(shas, names, strict=True)
            )
            git_bytes(
                repo.path,
                "update-index",
                "--add",
                "--index-info",
                input_bytes=entries.encode(),
                env=env,
            )
        tree = git_bytes(repo.path, "write-tree", env=env).decode().strip()
    finally:
        index.unlink(missing_ok=True)
    message = f"agatha: content from {repo.node}"
    return repo.git(*node_identity(repo.node), "commit-tree", tree, "-m", message).strip()


def _push(repo: LogRepo, commit: str, lease: str | None) -> bool:
    """Replace the remote branch; False when it moved since `lease` (someone pushed first)."""
    try:
        repo.git(
            "push",
            "--quiet",
            f"--force-with-lease=refs/heads/{BRANCH}:{lease or ''}",
            "origin",
            f"{commit}:refs/heads/{BRANCH}",
        )
    except GitError as exc:
        repo.forget_remote()
        text = exc.stderr.lower()
        if "stale info" in text or "rejected" in text or "fetch first" in text:
            return False
        raise
    repo.pushed(BRANCH, commit)
    return True


def _content_mark(node: TeamNode, log_state: tuple[Any, ...]) -> str:
    store = ContentStore(node.home.content_dir(node.team))
    return json.dumps(
        {"log": list(log_state), "remote": node.log.remote_head(BRANCH), "local": store.listing()}
    )


def content_unchanged(node: TeamNode, log_state: tuple[Any, ...]) -> bool:
    """True when a content round would do nothing: the log (readers, suppressions), the
    remote branch and the local files are as the last round left them
    (docs/decisions/0186). Reads the remote from the log clone's probe."""
    try:
        before = (node.home.content_dir(node.team) / SYNCED).read_text()
    except OSError:
        return False
    try:
        return before == _content_mark(node, log_state)
    except GitError:
        return False


def sync_content(
    node: TeamNode, doc: Mapping[str, Any], log_state: tuple[Any, ...] | None = None
) -> ContentSync:
    """The content round of a sync, after the events (so suppressions are known).
    With `log_state` (the log `doc` is of), what it ended with is recorded for
    `content_unchanged`."""
    try:
        content = Content(node, doc)
        result = content.sync_branch(node.log)
        if log_state is not None:
            content.store.write(SYNCED, _content_mark(node, log_state).encode())
        return result
    except GitError as exc:
        raise SyncError(str(exc)) from exc
