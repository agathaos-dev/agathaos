"""Shortcut connector (docs/specs/06-web-queues-connectors-report.md; decisions 0123
and 0192).

Stories enter Agatha in two ways: a person maps Shortcut epics to initiatives of a
team (`agatha shortcut map`), and every new story of a mapped epic is proposed; or
a dev picks stories in the web (Settings > Integrations > Shortcut,
`agatha_node.shortcut_picker`) and imports them once. The API token is a local
secret, mode 0600, outside the config, the log and the repository:
`secrets/shortcut-<team>.token` (`agatha shortcut token`), else
`secrets/shortcut.token`, which a hosted server copies from
`AGATHA_SHORTCUT_TOKEN_FILE`. A poll, for a team with a token and a mapped epic or
an accepted story the connector proposed:

1. reads again (`GET`) each story whose proposal a person accepted since the
   last poll, so that an edit made while the proposal waited gives its update
   (a proposal's brief is not refreshed before acceptance);
2. lists each mapped epic's stories updated since that epic's cursor:
   - a story that no proposal names yet, and not archived, enters as a
     `task.proposed` by this node's system actor (source `shortcut`) with its
     `tracker` anchor and its description, redacted, as the brief;
   - a story whose proposal by the connector was accepted gives a system
     `task.updated` when its name or description differ from what the connector
     last imported for that task: the new title in `changes`, the new description
     as the brief, unless the task is worked in Agatha (a person's
     `task.updated`, a session, a PR or a state past open: record 0191, as for
     ClickUp), which is never updated from Shortcut again;
3. lists the stories updated since the last poll (`updated_at_start`, one request)
   when an accepted story lies outside every mapped epic (a picked one), and
   updates those as in 2;
4. writes on each story the connector proposed the label of the state core
   computed, `agatha:proposed`, `agatha:dismissed` or `agatha:<task state>`, when
   it differs from the label this node last wrote there. The story's other
   labels are kept: the whole set is sent and the answer checked, because the API
   documentation does not say whether `labels` replaces or adds.

Nothing here computes state: proposals, tasks and their states come from core's
projection, and the log says which stories were proposed (a story is never
proposed twice, spec question 0036). Requests stop at the client's budget or at
a 429; the next poll goes on from there. The connector's own bookkeeping (each
epic's cursor, the labels written, the stories read after acceptance, the picked
stories outside mapped epics and their cursor) is in
`teams/<team>/shortcut.json`; losing it costs requests, not correctness.
"""

from __future__ import annotations

import json
import logging
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from agatha_core.canonical import FormatError, canonical_bytes
from agatha_core.content import MAX_PLAINTEXT
from agatha_core.validate import Status
from agatha_shortcut import (
    BudgetSpent,
    RateLimited,
    ShortcutClient,
    ShortcutError,
    check_relabel,
    is_agatha,
    label_names,
    relabel,
    state_label,
)

from agatha_node.config import ConfigError, Home, write_private
from agatha_node.content import Content, ContentNotRecorded
from agatha_node.redact import env_secrets, redact
from agatha_node.team import TeamNode

SOURCE = "shortcut"
BRIEF_KIND = "task.brief"
TRUNCATED = "\n\n[Truncated: the full description is in Shortcut.]"

log = logging.getLogger("agatha.shortcut")

ClientFactory = Callable[[str], ShortcutClient]


def story_anchor(story: Mapping[str, Any]) -> dict[str, Any]:
    """The story's `tracker` anchor; its `url` is the story in Shortcut's app."""
    anchor: dict[str, Any] = {
        "kind": "tracker",
        "system": "shortcut",
        "type": "story",
        "id": int(story["id"]),
    }
    if isinstance(story.get("app_url"), str):
        anchor["url"] = story["app_url"]
    return anchor


def story_ids(anchors: Any) -> list[int]:
    """The Shortcut stories that `tracker` anchors name."""
    return [
        a["id"]
        for a in (anchors if isinstance(anchors, list) else ())
        if isinstance(a, dict)
        and a.get("system") == "shortcut"
        and a.get("type") == "story"
        and isinstance(a.get("id"), int)
    ]


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def story_title(story: Mapping[str, Any]) -> str:
    name = story.get("name")
    title = _nfc(name.strip()) if isinstance(name, str) else ""
    return title or f"Shortcut story {story['id']}"


def brief_text(story: Mapping[str, Any], secrets: list[str]) -> str:
    """The story's description, redacted, cut to fit a plaintext; "" without one."""
    return fit_brief(story.get("description"), secrets, TRUNCATED)


def fit_brief(description: Any, secrets: list[str], note: str) -> str:
    """A tracker item's description as a brief: redacted, NFC, cut to fit a plaintext
    with `note` after the cut; "" without one (the ClickUp connector uses it too)."""
    if not isinstance(description, str):
        return ""
    text = _nfc(redact(description.strip(), secrets))
    if _fits(text):
        return text
    low, high = 0, len(text)  # the longest prefix that fits with the note
    while low < high:
        mid = (low + high + 1) // 2
        if _fits(text[:mid] + note):
            low = mid
        else:
            high = mid - 1
    return text[:low] + note


def _fits(text: str) -> bool:
    try:
        return len(canonical_bytes({"kind": BRIEF_KIND, "text": text})) <= MAX_PLAINTEXT
    except FormatError:  # a cut through a combining sequence: not NFC
        return False


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


# -- configuration -------------------------------------------------------------


def set_token(home: Home, team: str | None, token: str) -> None:
    token = token.strip()
    if not token:
        raise ConfigError("the Shortcut token is empty")
    write_private(home.shortcut_token_path(team), token + "\n")


def read_token(home: Home, team: str) -> str | None:
    """The team's token, else the one every team falls back on; None without one."""
    for path in (home.shortcut_token_path(team), home.shortcut_token_path()):
        if path.exists():
            home.check_private(path)
            token = path.read_text(encoding="utf-8").strip()
            if token:
                return token
    return None


def tokens(home: Home, team: str) -> list[str]:
    """What to redact from an error of the team's Shortcut calls."""
    try:
        token = read_token(home, team)
    except ConfigError:
        token = None
    return [token, *env_secrets()] if token else env_secrets()


@dataclass
class Bookkeeping:
    """The connector's local record for a team (`teams/<team>/shortcut.json`)."""

    cursors: dict[str, str] = field(default_factory=dict)  # epic -> latest updated_at seen
    accepted: set[int] = field(default_factory=set)  # stories read after acceptance
    labels: dict[int, str] = field(default_factory=dict)  # story -> label written
    refused: dict[int, str] = field(default_factory=dict)  # story -> label not taken
    followed: set[int] = field(default_factory=set)  # accepted stories outside mapped epics
    since: str | None = None  # latest updated_at seen among `followed`
    defaults: dict[str, str] = field(default_factory=dict)  # picker's source -> initiative

    @classmethod
    def load(cls, home: Home, team: str) -> Bookkeeping:
        path = home.team_dir(team) / "shortcut.json"
        if not path.exists():
            return cls()
        doc = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            cursors={str(k): str(v) for k, v in doc.get("cursors", {}).items()},
            accepted={int(s) for s in doc.get("accepted", [])},
            labels={int(k): str(v) for k, v in doc.get("labels", {}).items()},
            refused={int(k): str(v) for k, v in doc.get("refused", {}).items()},
            followed={int(s) for s in doc.get("followed", [])},
            since=doc.get("since"),
            defaults={str(k): str(v) for k, v in doc.get("defaults", {}).items()},
        )

    def save(self, home: Home, team: str) -> None:
        doc = {
            "cursors": dict(sorted(self.cursors.items())),
            "accepted": sorted(self.accepted),
            "labels": {str(k): v for k, v in sorted(self.labels.items())},
            "refused": {str(k): v for k, v in sorted(self.refused.items())},
            "followed": sorted(self.followed),
            "since": self.since,
            "defaults": dict(sorted(self.defaults.items())),
        }
        write_private(home.team_dir(team) / "shortcut.json", json.dumps(doc, indent=1) + "\n")


@dataclass
class PollReport:
    proposed: int = 0
    updated: int = 0
    labeled: int = 0
    requests: int = 0
    notes: list[str] = field(default_factory=list)

    def describe(self) -> str:
        line = (
            f"{self.proposed} stories proposed, {self.updated} tasks updated, "
            f"{self.labeled} labels written, {self.requests} Shortcut requests"
        )
        return "\n".join([line, *self.notes])


@dataclass
class _Imported:
    """What the connector last imported into a task: its title and brief content."""

    title: str
    content: Mapping[str, Any] | None


class Connector:
    """One poll of one team's mapped epics (module docstring)."""

    def __init__(
        self,
        node: TeamNode,
        client: ShortcutClient,
        epics: Mapping[str, str],
        secrets: list[str] | None = None,
    ) -> None:
        self.node = node
        self.client = client
        self.epics = dict(epics)
        self.secrets = env_secrets() if secrets is None else secrets
        self.book = Bookkeeping.load(node.home, node.team)
        self.report = PollReport()
        self.doc: Mapping[str, Any] = {}
        self.stories: dict[int, list[str]] = {}  # story -> proposals naming it
        self.imported: dict[str, _Imported] = {}  # task -> the connector's last import
        self.worked: set[str] = set()  # tasks worked in Agatha: never updated again

    def poll(self) -> PollReport:
        try:
            self._refresh()
            self._read_accepted()
            for epic in sorted(self.epics, key=int):
                self._epic(epic)
            self._follow()
            self._refresh()
            self._write_labels()
        except (BudgetSpent, RateLimited) as exc:
            self.report.notes.append(f"stopped: {exc}")
        finally:
            self.book.save(self.node.home, self.node.team)
            self.report.requests = self.client.requests
        return self.report

    # -- what the log says -------------------------------------------------------

    def _refresh(self) -> None:
        self.doc = self.node.refresh().doc
        self.stories = {}
        for proposal_id, proposal in self.doc["task_proposals"].items():
            for story in story_ids(proposal.get("tracker")):
                self.stories.setdefault(story, []).append(proposal_id)
        invalid = {i["event"] for i in self.doc["invalid_by_authority"]}
        events = self.node.store.valid_events()
        by_id = {e["id"]: e for e in events}
        # A task worked in Agatha is no longer followed (record 0191, as for ClickUp);
        # its label still follows its state.
        from agatha_node.clickup import worked_tasks  # clickup imports this module

        self.worked = worked_tasks(self.doc, events)
        self.imported = {}
        for proposal_id, proposal in self.doc["task_proposals"].items():
            task = proposal.get("task")
            if (
                proposal["proposed_by"].get("source") == SOURCE
                and task in self.doc["tasks"]
                and task not in self.worked
            ):
                event = by_id[proposal_id]
                self.imported[task] = _Imported(event["data"]["title"], event.get("content"))
        for event in events:
            imported = self.imported.get(event["data"].get("task", ""))
            if (
                event["type"] != "task.updated"
                or imported is None
                or event["id"] in invalid
                or event["actor"].get("source") != SOURCE
            ):
                continue
            if "title" in event["data"]["changes"]:
                imported.title = event["data"]["changes"]["title"]
            if "content" in event:
                imported.content = event["content"]

    def _accepted_tasks(self, story: int) -> list[str]:
        found = []
        for proposal_id in self.stories.get(story, []):
            proposal = self.doc["task_proposals"][proposal_id]
            task = proposal.get("task")
            if proposal["state"] == "accepted" and task in self.imported:
                found.append(str(task))
        return found

    # -- stories -----------------------------------------------------------------

    def _read_accepted(self) -> None:
        for story_id in sorted(self.stories):
            if story_id in self.book.accepted or not self._accepted_tasks(story_id):
                continue
            try:
                story = self.client.story(story_id)
            except (BudgetSpent, RateLimited):
                raise
            except ShortcutError as exc:
                self.report.notes.append(f"story {story_id}: {exc}")
                continue
            if str(story.get("epic_id")) not in self.epics:
                self.book.followed.add(story_id)
                self._seen(story)
            if self._update(story):
                self.book.accepted.add(story_id)

    def _seen(self, story: Mapping[str, Any]) -> None:
        updated = story.get("updated_at")
        if isinstance(updated, str) and (
            self.book.since is None or _time(updated) > _time(self.book.since)
        ):
            self.book.since = updated

    def _follow(self) -> None:
        """The accepted stories no mapped epic lists (picked in the web): those updated
        since the last poll, in one request, compared as in `_update`."""
        followed = {s for s in self.book.followed if self._accepted_tasks(s)}
        if not followed or self.book.since is None:
            return
        since = self.book.since
        stories = self.client.query_stories(
            {"updated_at_start": since, "includes_description": True}
        )
        done = True
        for story in sorted(stories, key=lambda s: int(s["id"])):
            if int(story["id"]) in followed:
                done = self._update(story) and done
        if done:
            for story in stories:
                self._seen(story)

    def _epic(self, epic: str) -> None:
        initiative = self.epics[epic]
        known = self.doc["initiatives"].get(initiative)
        if known is None or known.get("state") == "cancelled":
            self.report.notes.append(
                f"epic {epic}: initiative {initiative} is unknown or cancelled"
            )
            return
        since = self.book.cursors.get(epic)
        stories = self.client.search_stories(int(epic), since)
        done = True
        for story in sorted(stories, key=lambda s: int(s["id"])):
            if int(story["id"]) in self.stories:
                done = self._update(story) and done
            elif not story.get("archived"):
                done = self._propose(story, initiative) and done
        times = [s["updated_at"] for s in stories if isinstance(s.get("updated_at"), str)]
        if done and times:
            latest = max(times, key=_time)
            if since is None or _time(latest) > _time(since):
                self.book.cursors[epic] = latest

    def _seal(self, initiative: str, text: str, story_id: int) -> dict[str, str] | None:
        try:
            # Keys and readers from this poll's projection; key files are read from disk.
            return Content(self.node, self.doc).seal(initiative, {"kind": BRIEF_KIND, "text": text})
        except ContentNotRecorded as exc:
            self.report.notes.append(f"story {story_id}: brief not recorded: {exc}")
            return None

    def _emit(self, type_: str, data: Mapping[str, Any], content: Any, story_id: int) -> bool:
        actor = self.node.emitter.system_actor(SOURCE)
        _, result = self.node.emitter.emit(type_, actor, data, content)
        if result.status is not Status.VALID:
            self.report.notes.append(
                f"story {story_id}: {type_} {result.status.value}: {result.reason} {result.detail}"
            )
            return False
        return True

    def _propose(self, story: Mapping[str, Any], initiative: str) -> bool:
        """The story as a system task proposal; False to try again at the next poll."""
        story_id = int(story["id"])
        text = brief_text(story, self.secrets)
        content = None
        if text:
            content = self._seal(initiative, text, story_id)
            if content is None:
                return False
        data = {
            "initiative": initiative,
            "title": story_title(story),
            "anchors": [story_anchor(story)],
        }
        if not self._emit("task.proposed", data, content, story_id):
            return False
        self.stories[story_id] = []  # proposed: never again (the next refresh names it)
        self.report.proposed += 1
        return True

    def _update(self, story: Mapping[str, Any]) -> bool:
        """A `task.updated` for each accepted task of the story whose title or brief
        differs from the connector's last import; False to try again later."""
        story_id = int(story["id"])
        ok = True
        for task_id in self._accepted_tasks(story_id):
            imported = self.imported[task_id]
            changes: dict[str, Any] = {}
            title = story_title(story)
            if title != imported.title:
                changes["title"] = title
            text = brief_text(story, self.secrets)
            content = None
            if text and text != self._text(imported.content):
                initiative = str(self.doc["tasks"][task_id]["initiative"])
                content = self._seal(initiative, text, story_id)
                ok = ok and content is not None
            if not changes and content is None:
                continue
            data = {"task": task_id, "changes": changes, "anchors": [story_anchor(story)]}
            if self._emit("task.updated", data, content, story_id):
                self.report.updated += 1
                imported.title = changes.get("title", imported.title)
                imported.content = content or imported.content
            else:
                ok = False
        return ok

    def _text(self, content: Mapping[str, Any] | None) -> str | None:
        """The text of a brief the connector imported; None when it cannot be read."""
        if content is None:
            return None
        opened = Content(self.node, self.doc).text(content, BRIEF_KIND)
        return str(opened["text"]) if opened["state"] == "available" else None

    # -- labels ------------------------------------------------------------------

    def label(self, story_id: int) -> str | None:
        """The label of the state core computed for the story, if the connector
        proposed it: its accepted task's state, else its proposal's."""
        proposals = [
            self.doc["task_proposals"][p]
            for p in self.stories.get(story_id, [])
            if self.doc["task_proposals"][p]["proposed_by"].get("source") == SOURCE
        ]
        if not proposals:
            return None
        for proposal in proposals:
            if proposal["state"] == "accepted" and proposal.get("task") in self.doc["tasks"]:
                return state_label(str(self.doc["tasks"][proposal["task"]]["state"]))
        if any(p["state"] == "proposed" for p in proposals):
            return state_label("proposed")
        return state_label("dismissed")

    def _write_labels(self) -> None:
        for story_id in sorted(self.stories):
            wanted = self.label(story_id)
            if wanted is None or wanted in (
                self.book.labels.get(story_id),
                self.book.refused.get(story_id),
            ):
                continue
            try:
                self._write_label(story_id, wanted)
            except (BudgetSpent, RateLimited):
                raise
            except ShortcutError as exc:
                self.report.notes.append(f"story {story_id}: {exc}")

    def _write_label(self, story_id: int, wanted: str) -> None:
        if self.client.remaining < 2:  # a GET then a PUT: never a GET wasted
            raise BudgetSpent(f"{self.client.budget} requests made; the next poll goes on")
        names = label_names(self.client.story(story_id))
        if [n for n in names if is_agatha(n)] != [wanted]:
            sent = relabel(names, wanted)
            answered = label_names(self.client.set_labels(story_id, sent))
            problems = check_relabel(sent, answered)
            if problems:
                self.book.refused[story_id] = wanted
                self.report.notes.append(
                    f"story {story_id}: Shortcut did not take the labels sent "
                    f"({', '.join(problems)}); not written again until the state changes"
                )
                return
            self.report.labeled += 1
        self.book.labels[story_id] = wanted
        self.book.refused.pop(story_id, None)


def poll_team(home: Home, team: str, factory: ClientFactory | None = None) -> PollReport | None:
    """One poll of a team; None when it has no token, or neither a mapped epic nor an
    accepted story the connector proposed."""
    config = home.load()
    _, team_config = config.team(team)
    token = read_token(home, team)
    if token is None:
        return None
    with TeamNode(home, team, config) as node:
        if not team_config.shortcut_epics:
            doc = node.refresh().doc
            if not any(
                p["proposed_by"].get("source") == SOURCE and p["state"] == "accepted"
                for p in doc["task_proposals"].values()
            ):
                return None
        if not node.node_key_registered():
            raise ConfigError("this node's key is not registered in the team yet")
        client = (factory or ShortcutClient)(token)
        try:
            return Connector(
                node, client, team_config.shortcut_epics, [token, *env_secrets()]
            ).poll()
        finally:
            client.close()


def poll_all(home: Home, factory: ClientFactory | None = None) -> dict[str, str]:
    """One poll of every team with mapped epics and a token, as `agatha serve` runs it.
    Returns an error message per team that failed; the next poll tries again."""
    errors: dict[str, str] = {}
    for team in sorted(home.load().teams):
        try:
            report = poll_team(home, team, factory)
        except Exception as exc:  # offline, API or config errors: the next team still runs
            errors[team] = redact(str(exc) or type(exc).__name__, tokens(home, team))
            log.warning("Shortcut poll of team %s failed: %s", team, errors[team])
            continue
        if report is not None and (report.proposed or report.updated or report.labeled):
            log.info("team %s: %s", team, report.describe())
    return errors
