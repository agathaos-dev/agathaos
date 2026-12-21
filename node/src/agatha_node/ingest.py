"""Ingestion: facts from git, GitHub and deploy jobs as system events.

Emits, signed by this node as `system` (docs/specs/02-node.md, "Ingestion";
payload conventions in spec/SPEC.md appendix A):

- `delivery.observed(commit)` for commits carrying an `Agatha-Session` trailer,
  with `ref` = sha, a commit anchor, `session` (the first trailer) and, when
  there are several, `sessions` (all of them). Commits without the trailer are
  not emitted: they link nothing.
- `delivery.observed(pr_opened | pr_merged)` with `ref` = PR number, a `pr`
  anchor and one commit anchor per PR commit; `pr_merged` adds `merge_commit`
  and its anchor, and `merged_at`, the forge's merge time. `pr_closed`, with the
  `pr` anchor only, for a PR seen open and then closed without merge; a PR first
  seen closed without merge is not emitted. When the repository's clone has the
  merge commit, `pr_merged` also carries `changed_files` and a `file` anchor at
  the merge commit for each file it changes against its first parent, sorted by
  path and at most `MAX_FILE_ANCHORS` (decision 0125). A merge commit not in the
  clone yet leaves the merge's files unrecorded: ingestion never fetches.
- `evidence.recorded(review)` for each review submitted on a PR, read when its
  merge is first seen, before its `pr_merged`: `result` the review's state in
  lower case, `reviewer` its author's login, `ref` = `<number>/<review id>`, the
  `pr` anchor and a commit anchor of the commit reviewed (decision 0125).
- `evidence.recorded(ci)` for completed GitHub Actions runs, with a `ci` and a
  commit anchor, `repo` and `ref` = `<run id>/<attempt>`. The commits of the runs
  still open are kept in this node's store (`ci_running`): close gates wait for
  their evidence (decision 0119). A re-run keeps its run's `created_at`, so the
  runs of the commits at fault in this node's failed close-gate results are also
  listed by commit (decision 0120), and `since` lists from a date.
- `delivery.observed(deployment)` from `agatha ingest deploy`, with `ref` =
  `<env>:<sha>` and commit anchors for the deployed commit and the merge commits
  of merged PRs it contains.
- `evidence.recorded(analysis)` from `agatha ingest sarif`: the payload of
  `agatha-scan sarif`, with `ref` = `<sha>/sha256:<hex of the raw log>`, a `ci`
  anchor when the run is given and `task` when the task is; the raw SARIF goes
  to separable content, never into the event (decision 0083), trimmed when it
  does not fit, in the initiative of the task or of the commit's PRs' tasks
  (decision 0105).

`since` imports a repository's history from a date, before any task exists (a
pilot's baseline): commits and runs from it, and the PRs updated since it, less those
merged before it. The PRs are then listed without a conditional request, and their
cursor never moves back, so the regular ingestion goes on from where it was.

Idempotent: before emitting, the node looks for a stored valid or pending event
with the same (type, kind, repo, ref), whichever node emitted it; cursors per
source only bound what is read. A commit with a trailer naming a session this
node does not know yet is deferred and retried on the next run, never emitted
with a dangling reference.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, MutableMapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agatha_core import rules
from agatha_core.canonical import canonical_bytes
from agatha_core.content import MAX_PLAINTEXT
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.ids import is_event_id
from agatha_core.projection import project
from agatha_core.sqldb import Database
from agatha_core.utc import format_utc, parse_utc
from agatha_core.validate import Status

from agatha_node import github as github_api
from agatha_node.config import ConfigError
from agatha_node.content import Content, ContentNotRecorded
from agatha_node.gitcmd import GitError, git, git_bytes
from agatha_node.github import ClientFactory, GitHubClient, GitHubError, split_slug
from agatha_node.repos import RepoLink, read_link
from agatha_node.team import TeamNode

SESSION_TRAILER = "Agatha-Session"
CI_PROVIDER = "github-actions"
SARIF_SOURCE = "sarif"  # the system actor's `source` for analysis evidence from SARIF
SARIF_CONTENT_KIND = "analysis.sarif"
SARIF_MEDIA_TYPE = "application/sarif+json"
SARIF_ENCODING = "gzip+base64url"
# A trimmed SARIF keeps, per run, these fields: the tool with the rules its results use
# (without the help texts below), invocation outcomes, base URIs, artifact locations and
# results (decision 0105).
SARIF_RUN_FIELDS = ("tool", "invocations", "originalUriBaseIds", "artifacts", "results")
SARIF_HELP_FIELDS = ("help", "fullDescription")
# Commits listed by `head_sha` per repository and ingest cycle, in turn (decision 0120):
# at most 50 conditional requests every five minutes, most answered 304.
MAX_RERUN_COMMITS = 50
# The `file` anchors a merge carries at its merge commit (decision 0125); `changed_files`
# gives the total when a merge changes more.
MAX_FILE_ANCHORS = 200
DedupeKey = tuple[str, str, str, str]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS node_cursors (source TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS node_deferred (
    repo TEXT NOT NULL, sha TEXT NOT NULL, sessions TEXT NOT NULL, source TEXT NOT NULL,
    PRIMARY KEY (repo, sha));
CREATE TABLE IF NOT EXISTS node_ci_open (
    repo TEXT NOT NULL, sha TEXT NOT NULL, PRIMARY KEY (repo, sha));
"""


class IngestError(Exception):
    """Ingestion could not read a source (git or forge failure)."""


@dataclass
class IngestReport:
    emitted: Counter[str] = field(default_factory=Counter)  # by delivery or evidence kind
    skipped: int = 0  # already in the log
    deferred: list[str] = field(default_factory=list)  # repo@sha with unknown sessions
    files_unknown: list[str] = field(default_factory=list)  # repo#number merged, no files

    @property
    def total(self) -> int:
        return sum(self.emitted.values())

    def describe(self) -> str:
        parts = [f"{n} {k}" for k, n in sorted(self.emitted.items())] or ["nothing new"]
        text = "emitted " + ", ".join(parts) + f"; {self.skipped} already in the log"
        if self.deferred:
            text += f"; {len(self.deferred)} commits wait for unknown sessions"
        if self.files_unknown:
            text += (
                f"; {len(self.files_unknown)} merges without their files (merge commit not in "
                f"the clone): {', '.join(self.files_unknown)}"
            )
        return text


class Cursors(MutableMapping[str, str]):
    """Node-local cursors and ETags, in the team database (not in the log)."""

    def __init__(self, db: Database, prefix: str = "") -> None:
        self.db = db
        self.prefix = prefix

    def __getitem__(self, key: str) -> str:
        rows = self.db.query(
            "SELECT value FROM node_cursors WHERE source = ?", (self.prefix + key,)
        )
        if not rows:
            raise KeyError(key)
        return str(rows[0][0])

    def __setitem__(self, key: str, value: str) -> None:
        self.db.execute(
            "INSERT INTO node_cursors (source, value) VALUES (?, ?) "
            "ON CONFLICT (source) DO UPDATE SET value = excluded.value",
            (self.prefix + key, value),
        )

    def __delitem__(self, key: str) -> None:
        self.db.execute("DELETE FROM node_cursors WHERE source = ?", (self.prefix + key,))

    def __iter__(self) -> Iterator[str]:
        rows = self.db.query(
            "SELECT source FROM node_cursors WHERE source LIKE ? ORDER BY source",
            (self.prefix + "%",),
        )
        return (str(r[0])[len(self.prefix) :] for r in rows)

    def __len__(self) -> int:
        return sum(1 for _ in self)


def dedupe_key(type_: str, data: dict[str, Any]) -> DedupeKey | None:
    if type_ not in ("delivery.observed", "evidence.recorded"):
        return None
    if not all(k in data for k in ("kind", "repo", "ref")):
        return None
    return (type_, str(data["kind"]), str(data["repo"]), str(data["ref"]))


def parse_since(text: str) -> str:
    """`--since` as `YYYY-MM-DDTHH:MM:SSZ`, from that form or a date `YYYY-MM-DD` (its
    start, in UTC). ValueError for anything else: GitHub's listings take ISO 8601 only."""
    ms = parse_utc(text) if "T" in text else parse_utc(f"{text}T00:00:00Z")
    if ms is None:
        raise ValueError(f"--since {text!r}: expected YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ")
    return format_utc(ms)


def commit_anchor(repo: str, sha: str) -> dict[str, str]:
    return {"kind": "commit", "repo": repo, "sha": sha}


def analysis_ref(commit: str, raw: bytes) -> str:
    """`ref` of analysis evidence from SARIF: the commit and the SHA-256 of the raw log."""
    return f"{commit}/sha256:{hashlib.sha256(raw).hexdigest()}"


def pack_sarif(raw: bytes) -> dict[str, str]:
    """The separable-content plaintext of a raw SARIF log: its exact bytes, gzipped."""
    return {
        "kind": SARIF_CONTENT_KIND,
        "media_type": SARIF_MEDIA_TYPE,
        "encoding": SARIF_ENCODING,
        "data": b64url_encode(gzip.compress(raw, mtime=0)),
    }


def fits(plaintext: Mapping[str, Any]) -> bool:
    """Whether a plaintext is within the separable-content limit (SPEC section 3)."""
    return len(canonical_bytes(dict(plaintext))) <= MAX_PLAINTEXT


def _rule_slot(result: Mapping[str, Any], names: list[Any]) -> tuple[int | None, Any, Any]:
    """The component (0 is the driver, then the extensions), rule index and rule id a
    result names, as `agatha-scan sarif` resolves them (scanner/src/sarif.rs)."""
    rule = result.get("rule")
    rule = rule if isinstance(rule, Mapping) else {}
    component: int | None = 0
    index = result.get("ruleIndex")
    tool_component = rule.get("toolComponent")
    if isinstance(tool_component, Mapping):
        at = tool_component.get("index")
        if isinstance(at, int):
            component = at + 1
        else:
            name = tool_component.get("name")
            component = names.index(name) if name in names else None
        index = None
    index = rule.get("index", index)
    return component, index, rule.get("id", result.get("ruleId"))


def _trim_run(run: Mapping[str, Any]) -> dict[str, Any] | None:
    tool = run.get("tool")
    if not isinstance(tool, Mapping) or not isinstance(tool.get("driver"), Mapping):
        return None
    extensions = tool.get("extensions") or []
    results = run.get("results")
    if not isinstance(extensions, list) or not isinstance(results, list | None):
        return None
    components = [tool["driver"], *extensions]
    if not all(isinstance(c, Mapping) and isinstance(c.get("rules", []), list) for c in components):
        return None
    names = [c.get("name") for c in components]
    used: list[set[int]] = [set() for _ in components]
    ids: list[set[Any]] = [set() for _ in components]
    for result in results or []:
        if not isinstance(result, Mapping):
            return None
        component, index, rule_id = _rule_slot(result, names)
        if component is None or component >= len(components):
            continue
        if isinstance(index, int):
            used[component].add(index)
        elif isinstance(rule_id, str):
            ids[component].add(rule_id)
    renumbered: list[dict[int, int]] = []
    trimmed_components = []
    for n, component in enumerate(components):
        rules = component.get("rules", [])
        kept = [
            i
            for i, d in enumerate(rules)
            if i in used[n] or (isinstance(d, Mapping) and d.get("id") in ids[n])
        ]
        renumbered.append({old: new for new, old in enumerate(kept)})
        trimmed = {k: v for k, v in component.items() if k not in ("rules", "notifications")}
        if "rules" in component:
            trimmed["rules"] = [
                {k: v for k, v in rules[i].items() if k not in SARIF_HELP_FIELDS}
                if isinstance(rules[i], Mapping)
                else rules[i]
                for i in kept
            ]
        trimmed_components.append(trimmed)
    out: dict[str, Any] = {k: run[k] for k in SARIF_RUN_FIELDS if k in run}
    out["tool"] = {"driver": trimmed_components[0]}
    if "extensions" in tool:
        out["tool"]["extensions"] = trimmed_components[1:]
    if isinstance(run.get("invocations"), list):
        out["invocations"] = [
            {k: v for k, v in i.items() if k == "executionSuccessful"}
            for i in run["invocations"]
            if isinstance(i, Mapping)
        ]
    if isinstance(run.get("artifacts"), list):
        out["artifacts"] = [
            {k: v for k, v in a.items() if k == "location"} if isinstance(a, Mapping) else a
            for a in run["artifacts"]
        ]
    if results is not None:
        out["results"] = [_renumber(r, names, renumbered) for r in results]
    return out


def _renumber(
    result: Mapping[str, Any], names: list[Any], renumbered: list[dict[int, int]]
) -> dict[str, Any]:
    component, _, _ = _rule_slot(result, names)
    found = dict(result)
    if component is None or component >= len(renumbered):
        return found
    new = renumbered[component]
    if isinstance(found.get("ruleIndex"), int):
        found["ruleIndex"] = new.get(found["ruleIndex"], found["ruleIndex"])
    rule = found.get("rule")
    if isinstance(rule, Mapping) and isinstance(rule.get("index"), int):
        found["rule"] = {**rule, "index": new.get(rule["index"], rule["index"])}
    return found


def trim_sarif(raw: bytes) -> bytes | None:
    """A trimmed SARIF log of `raw`, for when the raw one does not fit (decision 0105).

    Each run keeps its results, the rules they use without help texts (`help`,
    `fullDescription`), renumbered in the results, the outcome of its invocations, its
    base URIs and the locations of its artifacts: what `agatha-scan sarif` reads, so
    the trimmed log gives the same payload. None when `raw` is not a SARIF log of that
    form.
    """
    try:
        log = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(log, dict) or not isinstance(log.get("runs"), list):
        return None
    runs = [_trim_run(run) if isinstance(run, Mapping) else None for run in log["runs"]]
    if any(run is None for run in runs):
        return None
    out = {k: log[k] for k in ("$schema", "version") if k in log}
    out["runs"] = runs
    return json.dumps(out, separators=(",", ":")).encode()


def unpack_sarif(plaintext: Mapping[str, Any]) -> bytes:
    """The raw SARIF log of a `pack_sarif` plaintext. ValueError for anything else."""
    if plaintext.get("kind") != SARIF_CONTENT_KIND or plaintext.get("encoding") != SARIF_ENCODING:
        raise ValueError("not a raw SARIF log")
    return gzip.decompress(b64url_decode(str(plaintext["data"])))


def commit_files(clone: Path, sha: str) -> list[bytes] | None:
    """The paths a commit changes against its first parent (every file of a root
    commit), as git gives them, from a local clone; None when the clone does not have it."""
    try:
        parents = git(clone, "rev-list", "--parents", "-n", "1", sha).split()[1:]
        args = [parents[0], sha] if parents else ["--root", sha]
        out = git_bytes(clone, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", *args)
    except GitError:
        return None
    return sorted(path for path in out.split(b"\0") if path)


def file_anchors(repo: str, sha: str, paths: Iterable[bytes]) -> list[dict[str, str]]:
    """`file` anchors at a commit for the paths that are text in canonical form (UTF-8
    and NFC), sorted by path, without repeats, at most `MAX_FILE_ANCHORS`."""
    names = set()
    for raw in paths:
        try:
            name = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if unicodedata.is_normalized("NFC", name):
            names.add(name)
    return [
        {"kind": "file", "repo": repo, "path": name, "commit": sha}
        for name in sorted(names)[:MAX_FILE_ANCHORS]
    ]


def _is_nfc(value: Any) -> bool:
    if isinstance(value, str):
        return unicodedata.is_normalized("NFC", value)
    if isinstance(value, Mapping):
        return all(_is_nfc(k) and _is_nfc(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_is_nfc(v) for v in value)
    return True


def content_scope(
    doc: Mapping[str, Any], repo: str, commit: str, task: str | None
) -> tuple[str, str]:
    """The scope of an analysis's raw SARIF and how to say it: the task's initiative;
    without a task, the initiative of the tasks of the PRs that count and contain the
    commit (`prs.<key>.commits`), when they share one; else the team (decision 0105)."""
    if task is not None:
        return str(doc["tasks"][task]["initiative"]), "the task's initiative"
    anchor = {"repo": repo, "sha": commit}
    initiatives = {
        str(doc["tasks"][t]["initiative"])
        for pr in doc["prs"].values()
        if pr["state"] != "closed" and anchor in pr.get("commits", ())
        for t in pr["tasks"]
    }
    if len(initiatives) == 1:
        return initiatives.pop(), "the initiative of the commit's PR"
    return "team", "the team scope"


def parse_session_trailers(message: str, cwd: Path) -> list[str]:
    """`Agatha-Session` values of a commit message, with git's trailer rules."""
    output = git(cwd, "interpret-trailers", "--parse", input_text=message)
    values = []
    for line in output.splitlines():
        key, _, value = line.partition(":")
        if key.strip().lower() == SESSION_TRAILER.lower():
            values.append(value.strip())
    return values


def rotate(items: list[str], start: int, size: int) -> tuple[list[str], int]:
    """At most `size` of `items` from `start`, wrapping around, and where the next
    window starts: every item is reached within `len(items) / size` windows."""
    if len(items) <= size:
        return list(items), 0
    start %= len(items)
    return (items + items)[start : start + size], (start + size) % len(items)


def _started(run: Mapping[str, Any]) -> Any:
    return run.get("run_started_at") or run["created_at"]


def ci_running(node: TeamNode) -> set[tuple[str, str]]:
    """`(repo, sha)` of the commits with a GitHub Actions run still open at this node's
    last `ingest ci` of their repository: their CI evidence is not in the log yet, so
    the node does not evaluate close gates on them (decision 0119)."""
    node.db.script(_SCHEMA)
    rows = node.db.query("SELECT repo, sha FROM node_ci_open")
    return {(str(repo), str(sha)) for repo, sha in rows}


class Ingestor:
    """Emits ingestion events for one team node."""

    def __init__(self, node: TeamNode, github: ClientFactory | None = None) -> None:
        if not node.node_key_registered():
            raise ConfigError(
                f"node key {node.config.key} is not registered in team {node.team}; "
                "run `agatha key register --node` and `agatha sync` first"
            )
        self.node = node
        self.github: ClientFactory = github or (lambda h, e: github_api.make_client(h, e))
        self.db = node.db
        self.db.script(_SCHEMA)
        self.cursors = Cursors(self.db)
        self.keys: set[DedupeKey] = set()
        self.sessions: set[str] = set()
        self.merges: dict[str, set[str]] = {}  # repo -> merge commits of merged PRs
        self._reruns: list[tuple[str, str]] | None = None
        for status in (Status.VALID, Status.PENDING):
            for row in node.store.rows(status):
                if row.event is not None:
                    self._index(row.event, status)

    def _index(self, event: dict[str, Any], status: Status) -> None:
        data = event.get("data") or {}
        key = dedupe_key(str(event.get("type")), data)
        if key is not None:
            self.keys.add(key)
        if status is not Status.VALID:
            return
        if event["type"] == "session.started":
            self.sessions.add(event["id"])
        if key is not None and key[1] == "pr_merged" and isinstance(data.get("merge_commit"), str):
            self.merges.setdefault(key[2], set()).add(data["merge_commit"])

    def _emit(
        self,
        type_: str,
        source: str,
        data: dict[str, Any],
        report: IngestReport,
        content: Mapping[str, Any] | None = None,
    ) -> bool:
        key = dedupe_key(type_, data)
        assert key is not None
        if key in self.keys:
            report.skipped += 1
            return False
        emitter = self.node.emitter
        event, result = emitter.emit(type_, emitter.system_actor(source), data, content)
        if result.status is Status.INVALID:
            raise IngestError(f"emitted {type_} was invalid: {result.reason} {result.detail}")
        self._index(event, result.status)
        report.emitted[key[1]] += 1
        return True

    # -- commits ---------------------------------------------------------------

    def commit(
        self, repo: str, sha: str, trailers: list[str], source: str, report: IngestReport
    ) -> None:
        """A commit with `Agatha-Session` trailers: emit, or defer until its sessions are known."""
        sessions = list(dict.fromkeys(s for s in trailers if is_event_id(s)))
        if not sessions:
            return
        if any(s not in self.sessions for s in sessions):
            self.db.execute(
                "INSERT INTO node_deferred (repo, sha, sessions, source) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (repo, sha) DO UPDATE "
                "SET sessions = excluded.sessions, source = excluded.source",
                (repo, sha, json.dumps(sessions), source),
            )
            report.deferred.append(f"{repo}@{sha}")
            return
        data: dict[str, Any] = {
            "kind": "commit",
            "repo": repo,
            "ref": sha,
            "anchors": [commit_anchor(repo, sha)],
            "session": sessions[0],
        }
        if len(sessions) > 1:
            data["sessions"] = sessions
        self._emit("delivery.observed", source, data, report)
        self.db.execute("DELETE FROM node_deferred WHERE repo = ? AND sha = ?", (repo, sha))

    def retry_deferred(self, report: IngestReport) -> None:
        rows = self.db.query(
            "SELECT repo, sha, sessions, source FROM node_deferred ORDER BY repo, sha"
        )
        for repo, sha, sessions, source in rows:
            self.commit(repo, sha, json.loads(sessions), source, report)

    def git_repo(self, path: Path, report: IngestReport, since: str | None = None) -> None:
        """Walk new commits of a local clone (branches, remotes, HEAD) for trailers."""
        link = read_link(path)
        self._check_team(link)
        cursor_key = f"git:{path}"
        try:
            tips = git(path, "rev-parse", "--branches", "--remotes", "HEAD").split()
            args = [
                "log",
                "-z",
                f"--format=%H%x1f%(trailers:key={SESSION_TRAILER},valueonly,separator=%x1d)",
            ]
            if since is not None:
                args.append(f"--since={since}")
            args += ["--branches", "--remotes", "HEAD"]
            if since is None and cursor_key in self.cursors:
                old = [t for t in json.loads(self.cursors[cursor_key]) if self._has_object(path, t)]
                args += ["--not", *old]
            output = git(path, *args)
        except GitError as exc:
            raise IngestError(str(exc)) from exc
        for record in output.split("\0"):
            sha, _, values = record.strip("\n").partition("\x1f")
            if sha and values.strip():
                trailers = [v.strip() for v in values.split("\x1d") if v.strip()]
                self.commit(link.repo, sha, trailers, "git", report)
        self.cursors[cursor_key] = json.dumps(sorted(set(tips)))

    @staticmethod
    def _has_object(path: Path, sha: str) -> bool:
        try:
            git(path, "cat-file", "-e", f"{sha}^{{commit}}")
        except GitError:
            return False
        return True

    def _check_team(self, link: RepoLink) -> None:
        if link.team != self.node.team:
            raise ConfigError(
                f"repo {link.repo} is linked to team {link.team}, not {self.node.team}"
            )

    # -- GitHub ----------------------------------------------------------------

    def github_repo(
        self,
        link: RepoLink,
        report: IngestReport,
        clone: Path | None = None,
        since: str | None = None,
    ) -> None:
        """Pull requests opened and merged, with their commits' trailers; the files of
        each merge from `clone`, the repository's local clone, when it has them.

        With `since` (`parse_since`), the PRs updated since it instead of since the
        cursor, less those merged before it.
        """
        self._check_team(link)
        host, owner, name = split_slug(link.repo)
        repo = link.repo
        client = self.github(host, Cursors(self.db, "etag:"))
        cursor_key = f"github-pulls:{repo}"
        newest = self.cursors.get(cursor_key)
        bound = since if since is not None else newest
        try:
            # A 304 answers for the listing a regular run walked down to its cursor only.
            for pr in client.pulls(owner, name, conditional=since is None):
                updated = str(pr["updated_at"])
                if bound is not None and updated < bound:
                    break
                newest = updated if newest is None else max(newest, updated)
                merged_at = pr.get("merged_at")
                if since is not None and merged_at is not None and str(merged_at) < since:
                    continue
                self._pull_request(client, owner, name, repo, pr, report, clone)
        except (GitHubError, OSError) as exc:
            raise IngestError(str(exc)) from exc
        finally:
            client.close()
        if newest is not None:
            self.cursors[cursor_key] = newest

    def _pull_request(
        self,
        client: GitHubClient,
        owner: str,
        name: str,
        repo: str,
        pr: dict[str, Any],
        report: IngestReport,
        clone: Path | None = None,
    ) -> None:
        number = int(pr["number"])
        merged = pr.get("merged_at") is not None
        opened_known = ("delivery.observed", "pr_opened", repo, str(number)) in self.keys
        merged_known = ("delivery.observed", "pr_merged", repo, str(number)) in self.keys
        if pr.get("state") == "closed" and not merged:
            if opened_known:  # seen open, now closed without merge
                pr_anchor = {"kind": "pr", "repo": repo, "number": number}
                closed = {"kind": "pr_closed", "repo": repo, "ref": number, "anchors": [pr_anchor]}
                self._emit("delivery.observed", "github", closed, report)
            return  # closed without merge before it was ever seen: it delivers nothing
        if opened_known and (merged_known or not merged):
            report.skipped += 1
            return
        commits = client.pull_commits(owner, name, number)
        anchors: list[dict[str, Any]] = [{"kind": "pr", "repo": repo, "number": number}]
        for commit in commits:
            sha = str(commit["sha"])
            anchors.append(commit_anchor(repo, sha))
            message = str((commit.get("commit") or {}).get("message", ""))
            if SESSION_TRAILER.lower() in message.lower():
                trailers = parse_session_trailers(message, self.node.log.path.parent)
                self.commit(repo, sha, trailers, "github", report)
        data = {"kind": "pr_opened", "repo": repo, "ref": number, "anchors": anchors}
        self._emit("delivery.observed", "github", data, report)
        if merged:
            for review in client.pull_reviews(owner, name, number):
                self._review(repo, number, review, report)
            merge_commit = pr.get("merge_commit_sha")
            merged_data: dict[str, Any] = {**data, "kind": "pr_merged", "anchors": list(anchors)}
            files: list[bytes] | None = None
            if isinstance(merge_commit, str) and merge_commit:
                merged_data["merge_commit"] = merge_commit
                if commit_anchor(repo, merge_commit) not in anchors:
                    merged_data["anchors"].append(commit_anchor(repo, merge_commit))
                files = None if clone is None else commit_files(clone, merge_commit)
                if files is not None:
                    merged_data["changed_files"] = len(files)
                    merged_data["anchors"] += file_anchors(repo, merge_commit, files)
            if parse_utc(pr.get("merged_at")) is not None:
                merged_data["merged_at"] = pr["merged_at"]
            if self._emit("delivery.observed", "github", merged_data, report) and files is None:
                report.files_unknown.append(f"{repo}#{number}")

    def _review(
        self, repo: str, number: int, review: Mapping[str, Any], report: IngestReport
    ) -> None:
        """A submitted review as evidence; a pending one (no `submitted_at`) is skipped."""
        state = review.get("state")
        if not review.get("submitted_at") or not isinstance(state, str) or not state:
            return
        refs: list[dict[str, Any]] = [{"kind": "pr", "repo": repo, "number": number}]
        if isinstance(review.get("commit_id"), str) and review["commit_id"]:
            refs.append(commit_anchor(repo, review["commit_id"]))
        data: dict[str, Any] = {
            "kind": "review",
            "result": state.lower(),
            "refs": refs,
            "repo": repo,
            "ref": f"{number}/{int(review['id'])}",
        }
        login = (review.get("user") or {}).get("login")
        if isinstance(login, str) and login:
            data["reviewer"] = login
        self._emit("evidence.recorded", "github", data, report)

    def _rerun_commits(self) -> list[tuple[str, str]]:
        """The commits of the CI evidence at fault in this node's failed close-gate
        results (core's `rules.close_rerun_commits`), computed once per ingestor."""
        if self._reruns is None:
            events = self.node.store.valid_events()
            doc = project(events).doc
            self._reruns = rules.close_rerun_commits(doc, events, self.node.config.key)
        return self._reruns

    def ci_repo(self, link: RepoLink, report: IngestReport, since: str | None = None) -> None:
        """Completed GitHub Actions runs as CI evidence; the commits of open ones kept.

        Runs are listed by creation from the cursor, or from `since` (an ISO 8601
        date). A re-run keeps its run's `created_at`, so the runs of the commits at
        fault in this node's failed close-gate results are also listed by commit
        (`head_sha`, at most `MAX_RERUN_COMMITS` per cycle, in turn, as conditional
        requests): a re-run there is ingested at the next cycle (decision 0120).
        """
        self._check_team(link)
        host, owner, name = split_slug(link.repo)
        client = self.github(host, Cursors(self.db, "etag:"))
        cursor_key = f"github-runs:{link.repo}"
        cursor = since if since is not None else self.cursors.get(cursor_key)
        reruns_key = f"github-reruns:{link.repo}"
        shas = [sha for repo, sha in self._rerun_commits() if repo == link.repo]
        window, next_start = rotate(shas, int(self.cursors.get(reruns_key, "0")), MAX_RERUN_COMMITS)
        newest: str | None = None
        oldest_open: str | None = None
        completed: list[dict[str, Any]] = []
        rerun: list[dict[str, Any]] = []
        running: set[str] = set()
        try:
            for run in client.runs(owner, name, cursor):
                created = str(run["created_at"])
                newest = created if newest is None else max(newest, created)
                if run.get("status") != "completed":
                    oldest_open = created if oldest_open is None else min(oldest_open, created)
                    running.add(str(run["head_sha"]))
                    continue
                completed.append(run)
            for sha in window:
                for run in client.commit_runs(owner, name, sha):
                    if run.get("status") != "completed":
                        running.add(str(run["head_sha"]))
                    else:
                        rerun.append(run)
        except (GitHubError, OSError) as exc:
            raise IngestError(str(exc)) from exc
        finally:
            client.close()
        # Oldest first, whatever the listing's order: the canonical order of the evidence
        # is then the order of the runs, and evidence rules read the latest (decision 0103).
        for run in sorted(completed, key=lambda r: (str(r["created_at"]), int(r["id"]))):
            self._run(link.repo, run, report)
        # Then the attempts found by commit, by the start of the attempt: a re-run is
        # newer than its run's creation says.
        for run in sorted(rerun, key=lambda r: (str(_started(r)), int(r["id"]))):
            self._run(link.repo, run, report)
        if window:
            self.cursors[reruns_key] = str(next_start)
        with self.db.transaction():
            self.db.execute("DELETE FROM node_ci_open WHERE repo = ?", (link.repo,))
            self.db.executemany(
                "INSERT INTO node_ci_open (repo, sha) VALUES (?, ?)",
                [(link.repo, sha) for sha in sorted(running)],
            )
        next_cursor = oldest_open or newest
        if next_cursor is not None:
            self.cursors[cursor_key] = next_cursor

    def _run(self, repo: str, run: dict[str, Any], report: IngestReport) -> None:
        run_id = int(run["id"])
        attempt = int(run.get("run_attempt") or 1)
        data: dict[str, Any] = {
            "kind": "ci",
            "result": str(run.get("conclusion") or "unknown"),
            "refs": [
                {"kind": "ci", "provider": CI_PROVIDER, "run": run_id},
                commit_anchor(repo, str(run["head_sha"])),
            ],
            "repo": repo,
            "ref": f"{run_id}/{attempt}",
        }
        if run.get("name"):
            data["workflow"] = str(run["name"])
        self._emit("evidence.recorded", CI_PROVIDER, data, report)

    # -- SARIF analyses ----------------------------------------------------------

    def analysis(
        self,
        payload: Mapping[str, Any],
        raw: bytes,
        report: IngestReport,
        run: int | None = None,
        task: str | None = None,
    ) -> list[str]:
        """Analysis evidence from `agatha-scan sarif`'s payload for the raw log `raw`.

        Adds `ref`, the `ci` anchor of `run` and `task`, seals the raw SARIF in
        separable content (`content_scope`), trimmed when it does not fit, and emits.
        Returns notes for the person: what happened to the raw SARIF, and anchors
        or rule ids left out because their text is not NFC (SPEC section 3).
        """
        data = dict(payload)
        refs = list(data.get("refs") or [])
        commits = [r["sha"] for r in refs if isinstance(r, Mapping) and r.get("kind") == "commit"]
        if data.get("kind") != "analysis" or len(commits) != 1:
            raise IngestError("the scanner's payload is not analysis evidence of one commit")
        notes = []
        kept = [r for r in refs if _is_nfc(r)]
        top = [r for r in data.get("top_rules") or [] if _is_nfc(r)]
        if len(kept) < len(refs) or len(top) < len(data.get("top_rules") or []):
            notes.append("left out anchors or rule ids whose text is not in Unicode NFC")
            if "top_rules" in data:
                data["top_rules"] = top
        if run is not None:
            kept.insert(0, {"kind": "ci", "provider": CI_PROVIDER, "run": run})
        data["refs"] = kept
        data["ref"] = analysis_ref(commits[0], raw)
        doc = self.node.state().doc
        if task is not None:
            data["task"] = task
        scope, where = content_scope(doc, str(data.get("repo", "")), commits[0], task)
        if dedupe_key("evidence.recorded", data) in self.keys:
            report.skipped += 1
            return notes
        if not _is_nfc(data):
            raise IngestError("the scanner's payload has text that is not in Unicode NFC")
        fields: dict[str, str] | None = None
        plaintext, what = pack_sarif(raw), "raw SARIF"
        if not fits(plaintext):
            trimmed = trim_sarif(raw)
            if trimmed is not None and fits(pack_sarif(trimmed)):
                plaintext, what = pack_sarif(trimmed), "trimmed SARIF (the raw one does not fit)"
        try:
            if not fits(plaintext):
                raise ContentNotRecorded(f"content over {MAX_PLAINTEXT} bytes, even trimmed")
            fields = Content(self.node, doc).seal(scope, plaintext)
            notes.append(f"{what} recorded in separable content ({where})")
        except ContentNotRecorded as exc:
            notes.append(f"raw SARIF not recorded: {exc}")
        self._emit("evidence.recorded", SARIF_SOURCE, data, report, fields)
        return notes

    # -- deployments -----------------------------------------------------------

    def deploy(
        self, repo: str, sha: str, env: str, path: Path | None, report: IngestReport
    ) -> None:
        """A deployment of `sha` to `env`, including the merge commits it contains."""
        anchors = [commit_anchor(repo, sha)]
        for merge_commit in sorted(self.merges.get(repo, set())):
            if (
                merge_commit != sha
                and path is not None
                and self._is_ancestor(path, merge_commit, sha)
            ):
                anchors.append(commit_anchor(repo, merge_commit))
        data = {
            "kind": "deployment",
            "repo": repo,
            "ref": f"{env}:{sha}",
            "anchors": anchors,
            "env": env,
            "commit": sha,
        }
        self._emit("delivery.observed", "deploy", data, report)

    @staticmethod
    def _is_ancestor(path: Path, ancestor: str, sha: str) -> bool:
        try:
            git(path, "merge-base", "--is-ancestor", ancestor, sha)
        except GitError:
            return False
        return True
