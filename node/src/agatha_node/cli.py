"""The `agatha` command (docs/specs/02-node.md, "CLI"; docs/decisions/0028).

Exit codes: 0 ok, 1 a check or sync failed, 2 usage or configuration error.
Commands that need a person's signature (`team create`, `org create|import|replicate`,
`project create`, `key register`, `initiative create|update`, `task create|update`,
`decision sign|reject|supersede`, `signal handle`, `person add`, `role grant`, `rule define|retire`,
`gate configure`) make
a draft, print its short id, its words (`agatha_node.phrase`) and the URL of the
web page where the person signs it with a passkey (docs/decisions/0036), and
exit 0. `key request --presence` prints the URL of the page that creates the
person's passkey, or the request token of one created already (decision 0129).
`gate eval` exits 0 when the gate passes and 1 when it fails; `gate reverify` 0
when it reproduces the evaluation and 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import webbrowser
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from shutil import which
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import agatha_core
import httpx2
from agatha_core.crypto import assertion_origin
from agatha_core.encoding import b64url_decode
from agatha_core.members import (
    log_scope,
    presence_keys,
    role_scopes,
)
from agatha_core.metrics import day_of
from agatha_core.projection import carries_rule, holders, replaced, target_key
from agatha_core.report import Window

from agatha_node import (
    __version__,
    baseline,
    drafts,
    gates,
    inbox,
    keyrequest,
    members,
    metrics,
    organizations,
    projects,
    replicas,
    scanner,
)
from agatha_node import report as change_report
from agatha_node.access import Invitation, issue_code, issue_invitation
from agatha_node.config import (
    DEFAULT_PORT,
    ConfigError,
    Home,
    check_hosted_origin,
    check_node_name,
    key_id_for,
)
from agatha_node.emit import wall_ms
from agatha_node.ingest import IngestError, Ingestor, IngestReport, parse_since
from agatha_node.projects import PROJECT_ENV
from agatha_node.repos import (
    RepoLink,
    check_slug,
    link_path,
    origin_slug,
    read_link,
    repo_root,
    write_link,
)
from agatha_node.sync import SyncError, SyncResult
from agatha_node.team import TeamNode, check_new_team, fresh_state, join
from agatha_node.verify import verify

if TYPE_CHECKING:
    from agatha_node.gateway import Gateway
    from agatha_node.hooks import ClaudeCodeInstall

OK, FAILED, USAGE = 0, 1, 2

Handler = Callable[[Home, argparse.Namespace], int]


def out(text: str) -> None:
    print(text)


def err(text: str) -> None:
    print(f"agatha: {text}", file=sys.stderr)


def describe_sync(result: SyncResult) -> str:
    imported = ", ".join(f"{n} {s}" for s, n in sorted(result.imported.items())) or "none"
    text = f"imported: {imported}; pushed {result.exported} events"
    if result.attempts > 1:
        text += f" after {result.attempts} attempts"
    if result.recovered:
        text += f"; committed {result.recovered} event files an interrupted sync left behind"
    if result.misnamed:
        text += f"; {len(result.misnamed)} misnamed files not imported: " + ", ".join(
            result.misnamed
        )
    if result.content is not None:
        if result.content.removed:
            text += "; removed suppressed content: " + ", ".join(result.content.removed)
        if result.content.pushed:
            text += "; content branch updated"
    return text


# -- commands -----------------------------------------------------------------


def cmd_init(home: Home, args: argparse.Namespace) -> int:
    private_key = None
    if args.key_file == "-":
        private_key = sys.stdin.read()
    elif args.key_file:
        try:
            private_key = Path(args.key_file).read_text(encoding="ascii")
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigError(f"cannot read {args.key_file}: {exc}") from exc
    config = home.init(args.node, private_key)
    out(f"node {config.node} created at {home.root}")
    out(f"node key {config.key}: {home.public_key(config)}")
    out("next: `agatha serve`, then `agatha open start` guides you to a first signed decision")
    return OK


# -- drafts signed in the web flow ---------------------------------------------


def web_origin(port: int) -> str:
    return f"http://localhost:{port}"


def _node_at(url: str) -> dict[str, Any] | None:
    try:
        doc = httpx2.get(url, timeout=2).json()
    except (httpx2.HTTPError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def serve_problem(port: int) -> str | None:
    """Why the page URL may not reach this node's `agatha serve`, or None.

    `localhost` resolves to 127.0.0.1 and ::1; both must answer as this node
    (docs/spec-questions/0006).
    """
    v4 = _node_at(f"http://127.0.0.1:{port}/api")
    v6 = _node_at(f"http://[::1]:{port}/api")
    if v4 is None and v6 is None:
        return f"agatha serve is not running on port {port}: start it, then open the URL"
    if v4 is None or (v6 is not None and v6.get("node") != v4.get("node")):
        return (
            f"two different servers answer on port {port} (127.0.0.1 and ::1): "
            "do not sign on that page (docs/spec-questions/0006)"
        )
    if not v4.get("web"):
        return "agatha serve runs without the web app: build web/ or restart it with --web-dir"
    return None


def describe_draft(draft: drafts.Draft) -> str:
    data = draft.body["data"]
    detail = {
        "role.granted": lambda: f"{data['role']} to {data['person']} ({data['scope']})",
        "role.revoked": lambda: f"{data['role']} of {data['person']} ({data['scope']})",
        "person.added": lambda: f"{data['person']} ({data['name']})",
        "key.revoked": lambda: str(data["key"]),
        "key.registered": lambda: f"{data['key']} ({data['key_class']}) of {data['person']}",
        "initiative.created": lambda: str(data["title"]),
        "initiative.updated": lambda: drafts.short_id(data["initiative"]),
        "task.created": lambda: str(data["title"]),
        "task.updated": lambda: f"{drafts.short_id(data['task'])} {describe_changes(data)}",
        "decision.signed": lambda: f"{drafts.short_id(data['proposal'])} choice {data['choice']}",
        "decision.rejected": lambda: drafts.short_id(data["proposal"]),
        "decision.proposed": lambda: str(data["subject"]),
        "decision.superseded": lambda: (
            f"{drafts.short_id(data['original'])} by {drafts.short_id(data['by'])}"
        ),
        "signal.handled": lambda: drafts.short_id(data["signal"]),
        "rule.defined": lambda: f"{data['rule'].get('kind')} ({describe_scope(data['scope'])})",
        "rule.retired": lambda: drafts.short_id(data["rule"]),
        "gate.configured": lambda: describe_gate(data),
        "trace_level.changed": lambda: f"level {data['level']} ({describe_scope(data['scope'])})",
        "project.created": lambda: f"{data['project']} ({data['name']})",
        "team.organization_set": lambda: str(data["organization"]),
        "team.created": lambda: str(data["name"]),
        "organization.created": lambda: str(data["name"]),
        "dependency.confirmed": lambda: describe_proposals(data),
        "proposal.dismissed": lambda: describe_proposals(data),
    }.get(draft.body["type"])
    text = f"draft {draft.short or draft.team}  {draft.body['type']}"
    text += f"  {detail()}" if detail else ""
    if "replicates" in data:
        text += f"  (replica, {draft.team})"
    if "content" in draft.body:
        text += f"  (with {drafts.CONTENT_KINDS[draft.body['type']]})"
    if draft.phrase is not None:
        text += f"\n  words: {draft.phrase}"
    return text


def describe_proposals(data: dict[str, Any]) -> str:
    """The proposal a confirmation or dismissal names, or how many its list names."""
    proposals = data.get("proposals")
    if isinstance(proposals, list):
        return f"{len(proposals)} proposals"
    return drafts.short_id(str(data.get("proposal")))


def describe_changes(data: dict[str, Any]) -> str:
    changes = data["changes"]
    parts = [f"title {changes['title']!r}"] if "title" in changes else []
    if "implements" in changes:
        ids = " ".join(drafts.short_id(d) for d in changes["implements"]) or "none"
        parts.append(f"implements {ids}")
    return ", ".join(parts) or "brief"


def describe_scope(scope: str) -> str:
    return scope if scope == "team" else f"initiative {drafts.short_id(scope)}"


def describe_gate(data: dict[str, Any]) -> str:
    text = f"{data['point']}, {plural(len(data['rules']), 'rule')}"
    if data["strict"]:
        text += ", strict"
    if data.get("evaluators"):
        text += ", evaluators " + " ".join(data["evaluators"])
    if data.get("replaces"):
        text += f", replaces {drafts.short_id(data['replaces'])}"
    return text


def open_page(
    home: Home, args: argparse.Namespace, page: str, what: str, code: str | None = None
) -> None:
    """Print the URL of a page of the web app, and open it when asked. On a local node
    it carries a one-use entry code (`#s=`), which a browser not yet signed in
    exchanges once for a local account session of 30 days (decision ec1fecee): later
    visits need no link. A hosted node's page signs people in with a passkey; an
    invitation carries its own code (`#c=`)."""
    hosted = home.load().hosted
    if code is not None:
        url = f"{hosted or web_origin(args.port)}/{page}#c={code}"
    elif hosted is not None:
        url = f"{hosted}/{page}"
    else:
        url = f"{web_origin(args.port)}/{page}#s={issue_code(home, wall_ms())}"
    out(f"{what} {url}")
    if hosted is not None and code is None:
        out("sign in with your passkey there")
    if page == "sign":
        out("check that the page shows the same words before you sign")
    problem = None if hosted else serve_problem(args.port)
    if problem is not None:
        err(problem)
    if args.open or (args.open is None and sys.stdout.isatty()):
        webbrowser.open(url)


def announce(home: Home, args: argparse.Namespace, page: str, made: Iterable[drafts.Draft]) -> None:
    """Print the drafts and a one-use URL of the page that signs them."""
    for draft in made:
        out(describe_draft(draft))
    open_page(home, args, page, "sign with your passkey at")


def team_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if not slug:
        raise ConfigError("pass --team: the name has no letters or digits for a team id")
    return "tm_" + slug


def resolve(text: str, candidates: Iterable[str], what: str) -> str:
    """A full event id from an id or a unique prefix of its hex digest (4+ digits)."""
    want = text.lower().removeprefix("sha256:")
    if re.fullmatch(r"[0-9a-f]{4,64}", want) is None:
        raise ConfigError(f"{what} {text!r} is not an event id or a prefix of one")
    found = sorted({c for c in candidates if c.removeprefix("sha256:").startswith(want)})
    if not found:
        raise ConfigError(f"no {what} {text} in this team")
    if len(found) > 1:
        shorts = ", ".join(drafts.short_id(f) for f in found)
        raise ConfigError(f"{what} {text} is ambiguous: {shorts}")
    return found[0]


def draft_ids(node: TeamNode, type_: str) -> list[str]:
    return [
        d.id
        for d in drafts.team_drafts(node.home, node.team)
        if d.body["type"] == type_ and d.id is not None
    ]


def make_draft(
    node: TeamNode, type_: str, data: dict[str, Any], brief: str | None = None
) -> drafts.Draft:
    try:
        return node.draft(type_, data, brief)
    except drafts.DraftError as exc:
        raise ConfigError(str(exc)) from exc


def read_brief(path: str | None) -> str | None:
    """The text of `--brief-file` (`-` reads stdin); None without one."""
    if path is None:
        return None
    try:
        text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    if not text.strip():
        raise ConfigError(f"{path} is empty: a brief needs text")
    return text


def comma_list(text: str) -> list[str]:
    """The values of an option that takes one value or several separated by commas.

    One value per option, not `nargs="+"`, so an option before a positional argument
    does not swallow it.
    """
    return [part.strip() for part in text.split(",") if part.strip()]


def decision_ids(node: TeamNode, doc: dict[str, Any], texts: Iterable[str]) -> list[str]:
    """`implements`: decisions (proposed in the log, or drafted here), sorted, no repeats."""
    candidates = [*doc["decisions"], *draft_ids(node, "decision.proposed")]
    return sorted({resolve(t, candidates, "decision") for t in texts})


def cmd_team_create(home: Home, args: argparse.Namespace) -> int:
    config = home.load()
    team = args.team or team_slug(args.name)
    check_new_team(home, team, args.log_remote)
    origins = args.origin or [web_origin(args.port)]
    draft = drafts.create_team(
        home, team, args.name, args.person, args.log_remote, origins, config.node, wall_ms()
    )
    out(f"team {team} ({args.name}): create the passkey of {draft.person} and sign team.created")
    announce(home, args, "register", [])
    return OK


def only_organization(home: Home, org: str | None) -> str:
    """`--org`, or the only organization log on this node."""
    found = sorted(t for t in home.load().teams if replicas.is_organization(t))
    if org is not None:
        return org
    if len(found) != 1:
        known = ", ".join(found) or "none"
        raise ConfigError(f"pass --org (organization logs on this node: {known})")
    return found[0]


def cmd_org_create(home: Home, args: argparse.Namespace) -> int:
    """`org create`: the founder's `organization.created`, like `team create` (spec 08)."""
    org = args.org or organizations.slug(args.name, "org_")
    origins = args.origin or [web_origin(args.port)]
    draft = organizations.create_organization(
        home, org, args.name, args.person, args.log_remote, origins, args.passkey, wall_ms,
        args.adopt_keys,
    )  # fmt: skip
    if draft.ready:
        out(f"organization {org} ({args.name}): sign organization.created")
        announce(home, args, "sign", [draft])
    else:
        out(
            f"organization {org} ({args.name}): create the passkey of {draft.person} "
            "and sign organization.created"
        )
        announce(home, args, "register", [])
    return OK


def cmd_org_import(home: Home, args: argparse.Namespace) -> int:
    """`org import --from TEAM`: add the team's people and passkeys to the organization
    log (spec 08, "Migration", step 2), each signed alone (SPEC section 3)."""
    org = only_organization(home, args.org)
    person = home.load().team(org)[1].person
    made = organizations.import_people(home, org, args.source, person)
    if not made:
        out(f"every person and passkey of {args.source} is in {org} already")
        return OK
    out(f"{plural(len(made), 'draft')}: these are originals, so each is signed alone")
    announce(home, args, "sign", made)
    return OK


def cmd_org_replicate(home: Home, args: argparse.Namespace) -> int:
    """`org replicate`: draft the replicas that bring a person up to date in the
    organization's projects on this node (decision 0146): an admin's, or the node's
    person's own node and encryption keys."""
    org = only_organization(home, args.org)
    config = home.load()
    signer = config.team(org)[1].person
    projects = args.project or sorted(replicas.projects_of(home, config, org))
    try:
        made = replicas.draft_replicas(home, config, org, args.person, projects, signer)
    except replicas.ReplicationRefused as exc:
        raise ConfigError(str(exc)) from exc
    if not made:
        out(f"{args.person} is up to date in {', '.join(projects) or 'no project'}")
        return OK
    announce(home, args, "sign", made)
    return OK


def cmd_project_create(home: Home, args: argparse.Namespace) -> int:
    """`project create`: `project.created` in the organization log and the project's log,
    new (`--log-remote`) or an existing team log (`--team`)."""
    org = only_organization(home, args.org)
    person = home.load().team(org)[1].person
    repos = [r for text in args.repo for r in comma_list(text)]
    made = organizations.create_project(
        home, org, person, args.name, repos, args.project, args.log_remote, args.existing
    )
    created, log = made
    project = created.body["data"]["project"]
    out(f"project {project} of {org}")
    if log.pending_team:
        out(describe_draft(created))
        if not log.ready:
            out(f"then create the passkey of {person} for {project} and sign team.created")
            announce(home, args, "register", [])
            return OK
        out(f"then team.created of {project} (with your passkey of {org})")
        announce(home, args, "sign", [])
        return OK
    announce(home, args, "sign", made)
    out(f"once both are signed and synced, `agatha team upgrade --project {project}`")
    return OK


def cmd_initiative_create(home: Home, args: argparse.Namespace) -> int:
    priority: int | str = int(args.priority) if args.priority.isdigit() else args.priority
    with TeamNode(home, args.team) as node:
        repos = [check_slug(r) for r in args.repo]
        draft = make_draft(
            node, "initiative.created", {"title": args.title, "repos": repos, "priority": priority}
        )
    announce(home, args, "sign", [draft])
    return OK


def cmd_initiative_update(home: Home, args: argparse.Namespace) -> int:
    """Draft `initiative.updated` with `changes` `{}` and the brief as its content."""
    brief = read_brief(args.brief_file)
    with TeamNode(home, args.team) as node:
        # An unsigned initiative.created too: its brief is signed after it (decision 0133).
        candidates = [*node.state().doc["initiatives"], *draft_ids(node, "initiative.created")]
        initiative = resolve(args.initiative, candidates, "initiative")
        data = {"initiative": initiative, "changes": {}}
        draft = make_draft(node, "initiative.updated", data, brief)
    announce(home, args, "sign", [draft])
    return OK


def cmd_task_create(home: Home, args: argparse.Namespace) -> int:
    brief = read_brief(args.brief_file)
    with TeamNode(home, args.team) as node:
        doc = node.state().doc
        if args.from_proposal:
            proposal = resolve(args.from_proposal, doc["task_proposals"], "task proposal")
            proposed = doc["task_proposals"][proposal]
            data = {
                "initiative": proposed["initiative"],
                "title": args.title or proposed["title"],
                "proposal": proposal,
            }
        else:
            if not args.initiative or not args.title:
                raise ConfigError("pass --initiative and --title, or --from-proposal")
            candidates = [*doc["initiatives"], *draft_ids(node, "initiative.created")]
            initiative = resolve(args.initiative, candidates, "initiative")
            data = {"initiative": initiative, "title": args.title}
        if args.implements:
            data["implements"] = decision_ids(node, doc, args.implements)
        draft = make_draft(node, "task.created", data, brief)
    announce(home, args, "sign", [draft])
    return OK


def cmd_task_update(home: Home, args: argparse.Namespace) -> int:
    """Draft `task.updated`: a new title, decisions it implements, a brief (decision 0107)."""
    if args.implements and args.clear_implements:
        raise ConfigError("pass --implements or --clear-implements, not both")
    brief = read_brief(args.brief_file)
    with TeamNode(home, args.team) as node:
        doc = node.state().doc
        task = resolve(args.task, [*doc["tasks"], *draft_ids(node, "task.created")], "task")
        changes: dict[str, Any] = {}
        if args.title is not None:
            changes["title"] = args.title
        if args.implements:
            changes["implements"] = decision_ids(node, doc, args.implements)
        elif args.clear_implements:
            changes["implements"] = []
        if not changes and brief is None:
            raise ConfigError("pass --title, --implements, --clear-implements or --brief-file")
        draft = make_draft(node, "task.updated", {"task": task, "changes": changes}, brief)
    announce(home, args, "sign", [draft])
    return OK


def decision_to_close(node: TeamNode, text: str) -> str:
    doc = node.state().doc
    proposal = resolve(text, doc["decisions"], "decision")
    state = doc["decisions"][proposal]["state"]
    if state != "proposed":
        raise ConfigError(f"decision {drafts.short_id(proposal)} is {state}, not proposed")
    return proposal


def cmd_decision_sign(home: Home, args: argparse.Namespace) -> int:
    choice: int | str = int(args.choice) if args.choice.isdigit() else args.choice
    with TeamNode(home, args.team) as node:
        proposal = decision_to_close(node, args.proposal)
        draft = make_draft(node, "decision.signed", {"proposal": proposal, "choice": choice})
    announce(home, args, "sign", [draft])
    return OK


def cmd_decision_reject(home: Home, args: argparse.Namespace) -> int:
    with TeamNode(home, args.team) as node:
        proposal = decision_to_close(node, args.proposal)
        draft = make_draft(node, "decision.rejected", {"proposal": proposal})
    announce(home, args, "sign", [draft])
    return OK


def anchors_of(node: TeamNode, event_id: str) -> list[Any]:
    stored = node.store.get(event_id)
    assert stored is not None and stored.event is not None
    return list(stored.event["data"]["anchors"])


def cmd_decision_supersede(home: Home, args: argparse.Namespace) -> int:
    """Draft a supersession by a decision already proposed (`--by`), or by a new
    proposal of the person drafted first (`--subject`, `--alternative`; decision 0064)."""
    if bool(args.by) == bool(args.subject or args.alternative):
        raise ConfigError("pass --by DECISION, or --subject and --alternative for a new proposal")
    if args.subject and not args.alternative:
        raise ConfigError("a new proposal needs at least one --alternative")
    with TeamNode(home, args.team) as node:
        doc = fresh_state(node).doc
        person = node.team_config.person
        original = resolve(args.original, doc["decisions"], "decision")
        waiting = drafts.team_drafts(home, node.team)
        made: list[drafts.Draft] = []
        try:
            if args.by:
                candidates = [*doc["decisions"], *draft_ids(node, "decision.proposed")]
                by = resolve(args.by, candidates, "decision")
            else:
                inbox.check_supersession(doc, person, original, waiting)
                recommended: int | str = (
                    int(args.recommended) if args.recommended.isdigit() else args.recommended
                )
                proposal = make_draft(
                    node,
                    "decision.proposed",
                    {
                        "subject": args.subject,
                        "alternatives": list(args.alternative),
                        "recommended": recommended,
                        "scope": doc["decisions"][original]["scope"],
                        "anchors": anchors_of(node, original),
                    },
                )
                assert proposal.id is not None
                made.append(proposal)
                waiting.append(proposal)
                by = proposal.id
            data = {"original": original, "by": by}
            inbox.check_action(doc, person, "decision.superseded", data, waiting)
        except inbox.ActionRefused as exc:
            raise ConfigError(str(exc)) from exc
        made.append(make_draft(node, "decision.superseded", data))
    announce(home, args, "sign", made)
    return OK


def cmd_signal_handle(home: Home, args: argparse.Namespace) -> int:
    from agatha_node import inbox

    with TeamNode(home, args.team) as node:
        doc = fresh_state(node).doc
        signal = resolve(args.signal, doc["signals"], "signal")
        state = doc["signals"][signal]["state"]
        if state != "raised":
            raise ConfigError(f"signal {drafts.short_id(signal)} is {state}, not raised")
        data = {"signal": signal, "action": args.action}
        waiting = drafts.team_drafts(home, node.team)
        try:
            inbox.check_action(doc, node.team_config.person, "signal.handled", data, waiting)
        except inbox.ActionRefused as exc:
            raise ConfigError(str(exc)) from exc
        draft = make_draft(node, "signal.handled", data)
    announce(home, args, "sign", [draft])
    return OK


def _proposal_draft(home: Home, args: argparse.Namespace, type_: str, field: str) -> int:
    """Draft a person event on a queue or dependency proposal, checked as the web's
    inbox checks it (core's `proposal_actions`, decision 0116)."""
    from agatha_node import inbox

    with TeamNode(home, args.team) as node:
        doc = fresh_state(node).doc
        what = "queue proposal" if args.what == "queue" else "dependency"
        named = resolve(args.proposal, doc[COLLECTIONS[args.what]], what)
        data: dict[str, Any] = {field: named}
        if type_ == "queue.confirmed":
            proposed = doc["queue_proposals"][named]["tasks"]
            order = args.order.split(",") if args.order else proposed
            data["tasks"] = [resolve(t, proposed, "task of the proposal") for t in order]
        waiting = drafts.team_drafts(home, node.team)
        try:
            inbox.check_action(doc, node.team_config.person, type_, data, waiting)
        except inbox.ActionRefused as exc:
            raise ConfigError(str(exc)) from exc
        draft = make_draft(node, type_, data)
    announce(home, args, "sign", [draft])
    return OK


# `agatha queue ...` and `agatha dependency ...`: the State collection of their proposals.
COLLECTIONS = {"queue": "queue_proposals", "dependency": "dependencies"}


def cmd_queue_confirm(home: Home, args: argparse.Namespace) -> int:
    return _proposal_draft(home, args, "queue.confirmed", "proposal")


def cmd_proposal_dismiss(home: Home, args: argparse.Namespace) -> int:
    return _proposal_draft(home, args, "proposal.dismissed", "proposal")


def cmd_dependency_confirm(home: Home, args: argparse.Namespace) -> int:
    return _dependency_lists(home, args, "dependency.confirmed")


def cmd_dependency_dismiss(home: Home, args: argparse.Namespace) -> int:
    return _dependency_lists(home, args, "proposal.dismissed")


def _proposed_by(node: TeamNode, proposal: str, who: str) -> bool:
    """`--proposed-by`: the proposal's agent tool, person or node is `who`."""
    stored = node.store.get(proposal)
    actor = stored.event["actor"] if stored is not None and stored.event is not None else {}
    return who in (actor.get("tool"), actor.get("person"), actor.get("node"))


def _dependency_lists(home: Home, args: argparse.Namespace, type_: str) -> int:
    """Draft `type_` on dependency proposals: those named, the open ones of an
    initiative (`--initiative`) or every open one the person may act on (`--all`),
    optionally of one proposer (`--proposed-by`). One draft per initiative and per
    `inbox.LIST_MAX` of its proposals, each checked as the web's inbox checks it; the
    Sign page signs up to BATCH_MAX drafts with one passkey prompt (decision e0e7a851)."""
    from agatha_core.ids import BATCH_MAX
    from agatha_core.proposals import proposal_actions

    from agatha_node import inbox

    chosen = [bool(args.proposals), args.initiative is not None, args.all]
    if sum(chosen) != 1:
        raise ConfigError("name dependency proposals, or pass --initiative or --all")
    if args.proposed_by is not None and args.proposals:
        raise ConfigError("--proposed-by goes with --initiative or --all")
    with TeamNode(home, args.team) as node:
        doc = fresh_state(node).doc
        person = node.team_config.person
        dependencies = doc["dependencies"]
        if args.proposals:
            named = [resolve(p, dependencies, "dependency") for p in args.proposals]
        else:
            scope = (
                resolve(args.initiative, doc["initiatives"], "initiative")
                if args.initiative is not None
                else None
            )
            named = [
                d
                for d, found in dependencies.items()
                if found["state"] == "proposed"
                and scope in (None, doc["tasks"][found["from"]]["initiative"])
                and (scope is not None or type_ in proposal_actions(doc, d, person))
            ]
            if args.proposed_by is not None:
                named = [d for d in named if _proposed_by(node, d, args.proposed_by)]
            if not named:
                raise ConfigError("no open dependency proposal to act on")
        waiting = drafts.team_drafts(home, node.team)
        made: list[drafts.Draft] = []
        for data in inbox.list_data(doc, named):
            try:
                inbox.check_action(doc, person, type_, data, [*waiting, *made])
            except inbox.ActionRefused as exc:
                raise ConfigError(str(exc)) from exc
            made.append(make_draft(node, type_, data))
    count = len(set(named))
    prompts = -(-len(made) // BATCH_MAX)
    out(
        f"{count} {'dependency' if count == 1 else 'dependencies'} in {len(made)} "
        f"draft{'' if len(made) == 1 else 's'}, "
        + ("one passkey prompt" if prompts == 1 else f"{prompts} passkey prompts")
    )
    announce(home, args, "sign", made)
    return OK


def cmd_dependency_withdraw(home: Home, args: argparse.Namespace) -> int:
    return _proposal_draft(home, args, "dependency.withdrawn", "dependency")


def _titled(doc: dict[str, Any], tasks: Iterable[str]) -> str:
    return "\n".join(
        f"  {n}. {drafts.short_id(t)} {doc['tasks'][t]['title']} ({doc['tasks'][t]['state']})"
        for n, t in enumerate(tasks, start=1)
    )


def cmd_queue_show(home: Home, args: argparse.Namespace) -> int:
    from agatha_core.queues import current_proposals

    with TeamNode(home, args.team) as node:
        doc = fresh_state(node).doc
        person = args.person or node.team_config.person
    if person not in doc["persons"]:
        raise ConfigError(f"no person {person} in this team")
    order = doc["queue_orders"].get(person, [])
    out(f"{person}: computed order (queue/1)" + ("" if order else ": no task"))
    if order:
        out(_titled(doc, order))
    for proposal in current_proposals(doc, person):
        found = doc["queue_proposals"][proposal]
        out(f"proposal {drafts.short_id(proposal)} ({found['state']}):")
        out(_titled(doc, found["tasks"]) or "  no task")
    confirmed = doc["queues"].get(person)
    if confirmed is None:
        out("no confirmed queue")
    else:
        out(f"confirmed queue (by {drafts.short_id(confirmed['confirmed_by'])}):")
        out(_titled(doc, confirmed["tasks"]) or "  no task")
    return OK


def cmd_queue_propose(home: Home, args: argparse.Namespace) -> int:
    from agatha_node.planning import propose_queue

    with TeamNode(home, args.team) as node:
        proposal = propose_queue(node)
    out(f"proposed {proposal}" if proposal else "nothing to propose: the order is unchanged")
    return OK


def cmd_queue_verify(home: Home, args: argparse.Namespace) -> int:
    from agatha_core.queues import recompute

    with TeamNode(home, args.team) as node:
        doc = fresh_state(node).doc
        proposal = resolve(args.proposal, doc["queue_proposals"], "queue proposal")
        events = node.store.valid_events()
    found = doc["queue_proposals"][proposal]
    order = recompute(events, proposal)
    if order is None:
        out(f"algorithm {found['basis'].get('algorithm')!r} unknown to this node: not checked")
        return FAILED
    basis = ", ".join(drafts.short_id(e) for e in found["basis"]["events"])
    if order == found["tasks"]:
        out(f"reproduced: the history of {basis} gives the same order ({len(order)} tasks)")
        return OK
    out(f"not reproduced: the history of {basis} gives")
    out(_titled(doc, order) or "  no task")
    return FAILED


def cmd_dependency_overlaps(home: Home, args: argparse.Namespace) -> int:
    from agatha_node.planning import propose_overlaps

    with TeamNode(home, args.team) as node:
        proposed = propose_overlaps(node)
    for dependency in proposed:
        out(f"proposed {dependency}")
    if not proposed:
        out("no new overlap between queued tasks of different people")
    return OK


def cmd_role_grant(home: Home, args: argparse.Namespace) -> int:
    with TeamNode(home, args.team) as node:
        whole = log_scope(node.state().doc)  # `team`, or `organization` in its log
        scope = args.scope or whole
        if scope != whole:
            candidates = [*node.state().doc["initiatives"], *draft_ids(node, "initiative.created")]
            scope = resolve(scope, candidates, "initiative")
        data = {"person": args.person or node.team_config.person, "role": args.role, "scope": scope}
        draft = make_draft(node, "role.granted", data)
    announce(home, args, "sign", [draft])
    return OK


def cmd_person_add(home: Home, args: argparse.Namespace) -> int:
    """`person add`: draft person.added (an admin of the log, organization or project),
    checked as the Settings page checks it (`members.check_action`)."""
    data = {"person": args.person, "name": args.name}
    with TeamNode(home, args.team) as node:
        person = node.team_config.person
        waiting = drafts.person_drafts(home, node.team, person)
        try:
            members.check_action(node.state().doc, person, "person.added", data, waiting)
        except inbox.ActionRefused as exc:
            raise ConfigError(str(exc)) from exc
        draft = make_draft(node, "person.added", data)
    announce(home, args, "sign", [draft])
    return OK


def cmd_team_organization(home: Home, args: argparse.Namespace) -> int:
    """`team organization`: draft team.organization_set (admin), which links an existing
    team log to its organization (spec 08, "Migration", step 3)."""
    data = {"organization": args.set, "project_event": args.project_event}
    with TeamNode(home, args.team) as node:
        draft = make_draft(node, "team.organization_set", data)
    announce(home, args, "sign", [draft])
    out("once it is signed and synced, `agatha team upgrade` moves this node's keys")
    return OK


def cmd_team_upgrade(home: Home, args: argparse.Namespace) -> int:
    """`team upgrade`: put a team into the organization its log names on this node
    (spec 08, "Migration", step 4)."""
    from agatha_node.team import upgrade

    team, _ = home.load().team(args.team)
    done = upgrade(home, team)
    out(f"team {team} is in {done.organization} on this node")
    for path in done.keys:
        out(f"key kept for {done.organization}: {path}")
    if not done.keys:
        out(f"new keys for {done.organization}: `agatha key register --node --encryption`")
    for path in done.links:
        out(f"wrote {path}")
    return OK


def cmd_team_origin(home: Home, args: argparse.Namespace) -> int:
    """`team origin --add`: draft team.origin_added (admin), such as the hosted origin
    (decisions 0137 and 0139)."""
    with TeamNode(home, args.team) as node:
        draft = make_draft(node, "team.origin_added", {"origin": args.add})
    announce(home, args, "sign", [draft])
    return OK


def cmd_team_rp_id(home: Home, args: argparse.Namespace) -> int:
    """`team rp-id --add`: draft team.rp_id_added (admin), the RP ID the team's origins
    share through Related Origin Requests (decision fe6874c9, decision record 0159)."""
    with TeamNode(home, args.team) as node:
        draft = make_draft(node, "team.rp_id_added", {"rp_id": args.add})
    announce(home, args, "sign", [draft])
    return OK


def cmd_sign(home: Home, args: argparse.Namespace) -> int:
    home.load()
    waiting = drafts.all_drafts(home)
    if not waiting:
        out("nothing to sign. Agatha is still watching.")
        return OK
    for draft in waiting:
        if draft.ready:
            out(describe_draft(draft))
        else:
            out(f"{draft.team}: {draft.body['type']} waits for the founder's passkey")
    page = "sign" if all(d.ready for d in waiting) else "register"
    announce(home, args, page, [])
    return OK


def cmd_inbox(home: Home, args: argparse.Namespace) -> int:
    config = home.load()
    for team in [args.team] if args.team else sorted(config.teams):
        with TeamNode(home, team) as node:
            person = node.team_config.person
            items = inbox.items_of(fresh_state(node).doc, person)
        count = len(items)
        out(f"{team}: {count} open item{'' if count == 1 else 's'} for {person}")
    open_page(home, args, "", "open your inbox at")
    return OK


# `agatha open PAGE`: the app's pages by name (web/src/routes.ts), else an entity's page.
PAGES = {
    "inbox": "",
    **{page: page for page in ("start", "board", "history", "sign", "settings")},
}
ENTITY_PAGES = {"tasks": "task", "decisions": "decision", "initiatives": "initiative"}


def cmd_open(home: Home, args: argparse.Namespace) -> int:
    """Print a one-use URL of a page of the web app: a web session lives in one tab
    (decision 0036), so a new tab, or a link to a task, needs a new code."""
    if args.page in PAGES:
        home.load()
        open_page(home, args, PAGES[args.page], f"open the {args.page} at")
        return OK
    if re.fullmatch(r"(sha256:)?[0-9a-fA-F]{4,64}", args.page) is None:
        names = ", ".join(PAGES)
        raise ConfigError(
            f"unknown page {args.page!r}: pass {names}, or a task, decision or initiative id"
        )
    with TeamNode(home, args.team) as node:
        doc = node.state().doc
        kinds = {entity: kind for kind in ENTITY_PAGES for entity in doc[kind]}
        found = resolve(args.page, kinds, "task, decision or initiative")
        path = f"t/{quote(node.team, safe='')}/{kinds[found]}/{quote(found, safe='')}"
    open_page(home, args, path, f"open {ENTITY_PAGES[kinds[found]]} {drafts.short_id(found)} at")
    return OK


def cmd_settings(home: Home, args: argparse.Namespace) -> int:
    home.load()
    open_page(home, args, "settings", "open the team settings at")
    return OK


def join_problems(doc: dict[str, Any], person: str) -> list[str]:
    """What `person` lacks in the team to sign from this node, in the order to fix it."""
    found = []
    if person not in doc["persons"]:
        found.append(f"{person} is not a member of the team yet: an admin adds them")
    if not any(doc["roles"].get(person, {}).values()):
        found.append(f"{person} holds no role in the team: an admin grants one")
    if not presence_keys(doc, person):
        found.append(
            f"{person} has no passkey in the team: run `agatha key request --presence` and "
            "send the request token it prints to an admin, who registers it"
        )
    return found


def cmd_team_join(home: Home, args: argparse.Namespace) -> int:
    team, result = join(home, args.log_remote, args.person, args.organization)
    organization = home.load().teams[team].organization
    within = f" of {organization}" if organization else ""
    out(f"joined team {team}{within}; {describe_sync(result)}")
    with TeamNode(home, team) as node:
        problems = join_problems(fresh_state(node).doc, args.person)
        for problem in problems:
            err(f"warning: {problem}")
        missing = [
            flag
            for flag, registered in (
                ("--node", node.node_key_registered()),
                ("--encryption", node.encryption_key_registered()),
            )
            if not registered
        ]
    if missing:
        then = "then " if problems else ""
        out(f"next: {then}`agatha key register {' '.join(missing)}` registers this node's keys")
    return OK


def other_node_key(node: TeamNode, name: str, public_key: str) -> dict[str, Any]:
    """`key.registered` data of another node's key (the CI's), held by this node's person.

    A node key is registered by its own person (SPEC section 9), so the other
    node acts for the person who signs; its private key never leaves it.
    """
    check_node_name(name)
    if name == node.config.node:
        raise ConfigError("--for-node names this node's own key: use `key register --node`")
    try:
        raw = b64url_decode(public_key)
    except ValueError:
        raw = b""
    if len(raw) != 32:
        raise ConfigError("--public-key must be base64url of a raw 32-byte ed25519 key")
    return {
        "key": key_id_for(name),
        "key_class": "node",
        "person": node.team_config.person,
        "public_key": public_key,
        "node": name,
    }


def key_draft(node: TeamNode, data: dict[str, Any]) -> drafts.Draft:
    """The waiting draft that registers this key, or a new one."""
    waiting = [
        d
        for d in drafts.team_drafts(node.home, node.team)
        if d.body["type"] == "key.registered" and d.body["data"] == data
    ]
    return waiting[0] if waiting else make_draft(node, "key.registered", data)


def cmd_key_register(home: Home, args: argparse.Namespace) -> int:
    if args.presence:
        return register_presence(home, args)
    if args.person or args.request:
        raise ConfigError("--person and --request go with --presence")
    if not args.node and not args.encryption:
        err("pass --node, --encryption (or both), or --presence with a request token")
        return USAGE
    if args.for_node and not args.public_key:
        raise ConfigError("--for-node needs --public-key (printed by `agatha init` on that node)")
    if args.public_key and not args.for_node:
        raise ConfigError("--public-key needs --for-node")
    if args.for_node and (not args.node or args.encryption):
        raise ConfigError("pass --node alone with --for-node")
    made = []
    with TeamNode(home, args.team) as node:
        keys = node.state().doc["keys"]
        wanted = []
        if args.for_node:
            wanted.append(("node", other_node_key(node, args.for_node, args.public_key)))
        elif args.node:
            wanted.append(("node", node.key_draft()["data"]))
        if args.encryption:
            wanted.append(("encryption", node.encryption_key_draft()["data"]))
        for what, data in wanted:
            if data["key"] in keys:
                out(f"{what} key {data['key']} is already registered in team {node.team}")
            else:
                made.append(key_draft(node, data))
    if made:
        announce(home, args, "sign", made)
    return OK


def register_presence(home: Home, args: argparse.Namespace) -> int:
    """`key register --presence`: an admin drafts the `key.registered` of another
    person's first passkey from their request token (decision 0129)."""
    if args.node or args.encryption or args.for_node or args.public_key:
        raise ConfigError("--presence registers one passkey: pass it without the node options")
    if not args.person or not args.request:
        raise ConfigError(
            "--presence needs --person and --request "
            "(the token printed by `agatha key request --presence` on that person's node)"
        )
    try:
        request = keyrequest.parse(args.request)
    except keyrequest.RequestError as exc:
        raise ConfigError(str(exc)) from exc
    with TeamNode(home, args.team) as node:
        if request.person != args.person:
            raise ConfigError(f"the request is for {request.person}, not {args.person}")
        try:
            needed = keyrequest.check_registration(
                home, fresh_state(node).doc, node.team, request, node.team_config.person
            )
        except keyrequest.RequestError as exc:
            raise ConfigError(str(exc)) from exc
        if not needed:
            out(f"passkey {request.key} of {request.person} is already registered")
            return OK
        draft = key_draft(node, request.data())
    out(f"fingerprint: {request.phrase}  ({request.fingerprint})")
    out(
        f"compare the words out loud with {request.person} before you sign: their node "
        "printed them with the token. Different words mean another key: do not sign"
    )
    announce(home, args, "sign", [draft])
    return OK


def keys_at(node: TeamNode, origin: str) -> set[str]:
    """Presence keys known to sign at `origin`: those of passkeys this node holds (a
    hosted node creates and learns its passkeys at its origin) and those of person
    events signed there. A passkey is bound to the host it was created for (its RP
    ID), so a localhost passkey cannot sign at a hosted origin."""
    found = {c.key for c in node.config.credentials.values()}
    for event in node.store.valid_events():
        signature = event.get("signature", {})
        if event["actor"]["kind"] == "person" and assertion_origin(signature) == origin:
            found.add(str(signature.get("key")))
    return found


def flags(args: argparse.Namespace) -> list[str]:
    """The `--person` and `--team` a command was given, to repeat it."""
    return [
        f"--{name} {value}" for name in ("person", "team") if (value := getattr(args, name, None))
    ]


def cmd_key_request(home: Home, args: argparse.Namespace) -> int:
    """`key request --presence`: a passkey of this node's person, created on this node
    and registered by an admin from the request token (decision 0129). On a hosted
    node, `--person` names whose passkey: the person creates it at the hosted origin
    (docs/decisions/0139)."""
    if not args.presence:
        err("pass --presence: node and encryption keys use `agatha key register`")
        return USAGE
    with TeamNode(home, args.team) as node:
        if args.person is not None and node.config.hosted is None:
            err("--person is for a hosted node: a local node requests its own person's passkey")
            return USAGE
        team, person = node.team, args.person or node.team_config.person
        doc = fresh_state(node).doc
        waiting = keyrequest.waiting(node.config, doc, team, person)
        registered = presence_keys(doc, person)
        hosted = node.config.hosted
        if hosted is not None:
            elsewhere = [k for k in registered if k not in keys_at(node, hosted)]
            registered = [k for k in registered if k not in elsewhere]
    if waiting and not args.new:
        for request in waiting:
            out(f"request token of passkey {request.key} of {person} in team {team}:")
            out(request.token)
            out(f"fingerprint: {request.phrase}  ({request.fingerprint})")
        again = " ".join(["agatha key request --presence --new", *flags(args)])
        out(
            "send the token to an admin of the team over a channel you trust. They run "
            f"`agatha key register --presence --person {person} --request TOKEN` (or Settings, "
            "Add a server), then read you the fingerprint words it shows: they must be these"
        )
        out(
            "this prints the passkey this node created before. If that passkey is lost, "
            "was deleted from the authenticator, or the admin cannot register its token, "
            f"create another one with `{again}`"
        )
        return OK
    if registered and not args.new:
        again = " ".join(["agatha key request --presence --new", *flags(args)])
        out(
            f"{person} has a passkey in team {team} already ({', '.join(registered)}): this "
            "node signs with it and learns it the first time. To create another one for "
            f"this node (the first is lost, or made for another address), run `{again}`"
        )
        return OK
    if hosted is not None and elsewhere:
        out(
            f"{person}'s passkeys ({', '.join(elsewhere)}) never signed at {hosted}: a passkey "
            "works only at the host it was created for, so this creates one there"
        )
    code = issue_invitation(home, wall_ms(), Invitation(team, person, person, request=True))
    open_page(home, args, "invite", f"create the passkey of {person} at", code)
    out("the page shows the request token; `agatha key request --presence` prints it again")
    return OK


def cmd_key_revoke(home: Home, args: argparse.Namespace) -> int:
    """`key revoke`: draft key.revoked, refused as the Settings page refuses it
    (`agatha_node.members.check_action`): a known, unrevoked key this node's person
    may revoke."""
    with TeamNode(home, args.team) as node:
        doc = fresh_state(node).doc
        data, person = {"key": args.key}, node.team_config.person
        try:
            waiting = drafts.team_drafts(home, node.team)
            members.check_action(doc, person, "key.revoked", data, waiting)
        except inbox.ActionRefused as exc:
            raise ConfigError(str(exc)) from exc
        draft = make_draft(node, "key.revoked", data)
    announce(home, args, "sign", [draft])
    return OK


# -- rules and gates ------------------------------------------------------------


def check_admin(doc: dict[str, Any], person: str, scope: str, what: str) -> None:
    """Refuse a draft its person could not sign: `rule.defined` and `gate.configured` need admin."""
    if scope not in role_scopes(doc, person):
        where = "team" if scope == "team" else f"initiative {drafts.short_id(scope)}"
        raise ConfigError(f"{person} is not an admin of {where}: {what} needs admin")


def cmd_trace_set(home: Home, args: argparse.Namespace) -> int:
    """Draft `trace_level.changed`: the level sessions on the scope's tasks start at."""
    with TeamNode(home, args.team) as node:
        doc = fresh_state(node).doc
        scope = args.scope
        if scope != "team":
            candidates = [*doc["initiatives"], *draft_ids(node, "initiative.created")]
            scope = resolve(scope, candidates, "initiative")
        person = node.team_config.person
        if person not in holders(doc["roles"], ("admin", "decider"), scope):
            raise ConfigError(
                f"{person} is not an admin or a decider of {describe_scope(scope)}: "
                "trace_level.changed needs one"
            )
        draft = make_draft(node, "trace_level.changed", {"scope": scope, "level": args.level})
    announce(home, args, "sign", [draft])
    return OK


def cmd_rule_define(home: Home, args: argparse.Namespace) -> int:
    try:
        rule = json.loads(args.rule)
    except ValueError as exc:
        raise ConfigError(f"--rule is not JSON: {exc}") from exc
    if not isinstance(rule, dict):
        raise ConfigError("--rule is not a JSON object")
    gates.check_rule_kind(rule)
    with TeamNode(home, args.team) as node:
        doc = fresh_state(node).doc
        scope = args.scope
        if scope != "team":
            candidates = [*doc["initiatives"], *draft_ids(node, "initiative.created")]
            scope = resolve(scope, candidates, "initiative")
        check_admin(doc, node.team_config.person, scope, "rule.defined")
        draft = make_draft(node, "rule.defined", {"rule": rule, "scope": scope})
    announce(home, args, "sign", [draft])
    return OK


def cmd_rule_retire(home: Home, args: argparse.Namespace) -> int:
    with TeamNode(home, args.team) as node:
        doc = fresh_state(node).doc
        version = resolve(args.version, doc["rules"], "rule version")
        rule = doc["rules"][version]
        if rule["origin"] != "rule.defined":
            raise ConfigError(
                f"{drafts.short_id(version)} is a decision's rule: supersede the decision "
                "(agatha decision supersede) instead of retiring it"
            )
        if "retired_by" in rule:
            raise ConfigError(
                f"rule {drafts.short_id(version)} was retired by "
                f"{drafts.short_id(rule['retired_by'])}"
            )
        check_admin(doc, node.team_config.person, rule["scope"], "rule.retired")
        draft = make_draft(node, "rule.retired", {"rule": version})
        listing = [g for g, d in doc["gates"].items() if version in d["rules"]]
    announce(home, args, "sign", [draft])
    if listing:
        out(
            f"once signed, the {plural(len(listing), 'gate')} listing it no longer enforce"
            f"{'s' if len(listing) == 1 else ''} it"
        )
    return OK


def cmd_gate_configure(home: Home, args: argparse.Namespace) -> int:
    if not args.rule and args.replaces is None:
        raise ConfigError("pass --rule, or --replaces to replace a gate with one without rules")
    with TeamNode(home, args.team) as node:
        doc = fresh_state(node).doc
        person = node.team_config.person
        waiting = drafts.team_drafts(home, node.team)
        candidates = [*doc["rules"], *draft_ids(node, "rule.defined")]
        candidates += [
            d.id
            for d in waiting
            if d.body["type"] == "decision.proposed" and carries_rule(d.body["data"]) and d.id
        ]
        versions = [resolve(r, candidates, "rule version") for r in args.rule or []]
        replaces = resolve(args.replaces, doc["gates"], "gate") if args.replaces else None
        data = gates.configure_data(
            args.point, versions, args.strict, args.evaluator or [], replaces
        )
        # The same check as a gate configured from the web's Settings (decision 0089).
        try:
            gates.check_configure(doc, person, data, waiting)
        except inbox.ActionRefused as exc:
            raise ConfigError(str(exc)) from exc
        draft = make_draft(node, "gate.configured", data)
        same_point = [
            g
            for g, d in doc["gates"].items()
            if d["point"] == args.point and g != replaces and not replaced(d)
        ]
    announce(home, args, "sign", [draft])
    if replaces is not None:
        out(f"once signed, gate {drafts.short_id(replaces)} counts at no point")
    if same_point:
        out(
            f"a new gate: the {plural(len(same_point), args.point + ' gate')} already configured "
            f"still count{'s' if len(same_point) == 1 else ''}; --replaces GATE replaces one"
        )
    return OK


def gate_target(
    doc: dict[str, Any], args: argparse.Namespace, checkout: bool
) -> tuple[gates.Target, str | None, Path | None]:
    """The target of `--pr`/`--task`, the anchors' repo and the code checkout.

    The checkout is `--path`, else the current repository when `checkout` (the
    gate enforces structural rules, or `--head` is not a full commit id).
    """
    path: Path | None = None
    if args.path is not None or checkout:
        path = repo_root(Path(args.path or "."))
    repo = check_slug(args.repo) if args.repo else None
    if repo is None and path is not None:
        try:
            repo = read_link(path).repo
        except ConfigError:
            repo = None
    if args.pr is not None:
        if repo is None:
            raise ConfigError("pass --repo with --pr (or run in a linked repository)")
        return gates.pr_target(repo, args.pr), repo, path
    return resolve(args.task, doc["tasks"], "task"), repo, path


def indexes_dir(args: argparse.Namespace) -> Path | None:
    return Path(args.indexes).resolve() if args.indexes else None


def describe_evaluation(evaluation: gates.Evaluation, point: str) -> list[str]:
    data = evaluation.data
    count = len(data["violations"])
    lines = [
        f"gate {drafts.short_id(data['gate'])} ({point}) on "
        f"{gates.describe_target(data['target'])} at "
        f"{data['commit'][:12]}: {data['result']}"
        + (f", {plural(count, 'violation')}" if count else "")
    ]
    for violation in data["violations"]:
        text = f"  {violation.get('kind', '?')} "
        if "from" in violation:
            text += f"{violation['from']} -> {violation['to']}"
        else:
            text += str(violation.get("reason"))
            if "found" in violation:
                text += f" (found {violation['found']})"
            anchors = violation.get("anchors")
            anchors = anchors if isinstance(anchors, list) else []
            prs = [a for a in anchors if isinstance(a, dict) and a.get("kind") == "pr"]
            text += "".join(f" on {gates.describe_target(pr)}" for pr in prs)
        lines.append(text + f" (rule {drafts.short_id(str(violation.get('rule', '')))})")
    return lines


def emit_evaluation(
    node: TeamNode, doc: dict[str, Any], evaluation: gates.Evaluation
) -> tuple[str, list[str]]:
    """Emit after the strict-gate check; then raise the signals of open disputes."""
    gates.check_trusted(doc, evaluation.data["gate"], node.config.key)
    event = gates.emit(node, evaluation.data)
    return event["id"], gates.raise_dispute_signals(node)


def report_emitted(evaluation_id: str, signals: list[str]) -> None:
    out(f"emitted gate.evaluated {drafts.short_id(evaluation_id)}")
    for signal in signals:
        out(f"raised signal {drafts.short_id(signal)} to the team's deciders: gate dispute")


def cmd_gate_eval(home: Home, args: argparse.Namespace) -> int:
    if not args.gate or (args.pr is None and args.task is None):
        raise ConfigError("pass --gate, and --pr or --task")
    with TeamNode(home, args.team) as node:
        doc = fresh_state(node).doc
        gate = resolve(args.gate, doc["gates"], "gate")
        gates.check_counts(doc, gate)
        checkout = gates.scans(doc, gate) or not gates.is_full_commit(args.head or "")
        target, repo, path = gate_target(doc, args, checkout)
        head = gates.full_commit(path, args.head or "HEAD")
        base = gates.full_commit(path, args.base) if args.base else None
        gates.check_base(doc, gate, base)
        try:
            evaluation = gates.evaluate(
                doc, gate, target, head, repo=repo, base=base, path=path,
                scanner=lambda: scanner.find(args.scanner), setup=args.setup,
                bin_dir=args.bin_dir, indexes=indexes_dir(args),
            )  # fmt: skip
        except gates.GateError as exc:
            err(str(exc))
            return FAILED
        for note in evaluation.notes:
            err(note)
        lines = describe_evaluation(evaluation, doc["gates"][gate]["point"])
        evaluation_id: str | None = None
        signals: list[str] = []
        if not args.dry_run:
            for other in gates.same_inputs(doc, node.store, evaluation.data):
                stored = node.store.get(other)
                assert stored is not None and stored.event is not None
                err(
                    f"this evaluation does not agree with evaluation {drafts.short_id(other)} "
                    f"({stored.event['data']['result']}) of the same inputs: it disputes it "
                    "(decision 0101)"
                )
            try:
                evaluation_id, signals = emit_evaluation(node, doc, evaluation)
            except gates.GateError as exc:
                show_evaluation(args, lines, evaluation, None, [])
                err(str(exc))
                return FAILED
    show_evaluation(args, lines, evaluation, evaluation_id, signals)
    return OK if evaluation.result == "passed" else FAILED


def show_evaluation(
    args: argparse.Namespace,
    lines: list[str],
    evaluation: gates.Evaluation,
    evaluation_id: str | None,
    signals: list[str],
) -> None:
    if args.json:
        shown = {
            "evaluation": evaluation_id,
            "data": evaluation.data,
            "base": evaluation.base,
            "signals": signals,
        }
        out(json.dumps(shown, indent=2, sort_keys=True))
        return
    for line in lines:
        out(line)
    if evaluation_id is not None:
        report_emitted(evaluation_id, signals)


def cmd_gate_reverify(home: Home, args: argparse.Namespace) -> int:
    with TeamNode(home, args.team) as node:
        doc = fresh_state(node).doc
        valid = [e["id"] for e in node.store.valid_events() if e["type"] == "gate.evaluated"]
        if args.evaluation:
            if args.gate or args.pr is not None or args.task:
                raise ConfigError("pass --evaluation, or --gate with --pr or --task")
            evaluation = resolve(args.evaluation, valid, "gate evaluation")
            repo = check_slug(args.repo) if args.repo else None
            path = repo_root(Path(args.path)) if args.path else None
        else:
            if not args.gate or (args.pr is None) == (args.task is None):
                raise ConfigError("pass --evaluation, or --gate with --pr or --task")
            gate = resolve(args.gate, doc["gates"], "gate")
            target, repo, path = gate_target(doc, args, False)
            latest = doc["gate_results"].get(gate, {}).get(target_key(target))
            if latest is None:
                raise ConfigError(
                    f"gate {drafts.short_id(gate)} has no evaluation of "
                    f"{gates.describe_target(target)}"
                )
            evaluation = latest["evaluation"]
        base = gates.full_commit(path, args.base) if args.base else None
        try:
            again = gates.reverify(
                node, doc, evaluation, base=base, path=path, repo=repo,
                scanner=lambda: scanner.find(args.scanner), setup=args.setup,
                bin_dir=args.bin_dir, indexes=indexes_dir(args),
            )  # fmt: skip
        except gates.GateError as exc:
            err(str(exc))
            return FAILED
        for note in again.again.notes:
            err(note)
        short = drafts.short_id(evaluation)
        stored = again.stored
        out(
            f"evaluation {short} says {stored['result']}; re-evaluated: {again.again.result} "
            f"(gate {drafts.short_id(stored['gate'])} on {gates.describe_target(stored['target'])} "
            f"at {stored['commit'][:12]})"
        )
        if again.reproduced:
            out(f"reproduced: {again.again.result}")
            return OK
        if again.differs:
            out(
                f"other inputs ({', '.join(again.differs)}): no dispute; nothing emitted. "
                "Run `agatha gate eval` to record a new evaluation"
            )
            if "base" not in stored and base is None:
                out("if it compared head with a base, pass the --base it was evaluated against")
            return FAILED
        out("same inputs, another result: disputed")
        try:
            evaluation_id, signals = emit_evaluation(node, doc, again.again)
        except gates.GateError as exc:
            err(str(exc))
            return FAILED
        report_emitted(evaluation_id, signals)
    return FAILED


def cmd_repo_link(home: Home, args: argparse.Namespace) -> int:
    """Link a repository to a project. A repository belongs to one project of an
    organization; linked in another organization too, its `repo.toml` keeps naming
    the first project and the other is selected with --project or AGATHA_PROJECT."""
    config = home.load()
    team, team_config = config.team(args.team)
    root = repo_root(Path(args.path))
    slug = args.repo or origin_slug(root)
    if slug is None:
        err("cannot derive the repo from `origin`; pass --repo host/owner/name")
        return USAGE
    org = team_config.organization
    existing = read_link(root) if link_path(root).exists() else None
    others = {name for name, t in config.teams.items() if str(root) in t.repos} - {team}
    if existing is not None and existing.team != team:
        others.add(existing.team)
    for other in sorted(others):
        held = config.teams.get(other)
        other_org = held.organization if held is not None else None
        if existing is not None and existing.team == other:
            other_org = existing.organization or other_org
        if org is not None and other_org == org:
            err(f"{root} is linked to project {other} of {org}: a repository belongs to one")
            err("project of an organization")
            return USAGE
    if str(root) not in team_config.repos:
        team_config.repos.append(str(root))
        home.save(config)
    if existing is not None and existing.team != team:
        out(f"linked {root} as {slug} in team {team}; its repo.toml selects {existing.team}:")
        out(f"select {team} there with --project {team} or {PROJECT_ENV}={team}")
        return OK
    target = write_link(root, RepoLink(team=team, repo=check_slug(slug), organization=org))
    out(f"linked {root} as {slug} in team {team} ({target})")
    return OK


# -- Shortcut connector (decision 0123) ----------------------------------------


def cmd_shortcut_token(home: Home, args: argparse.Namespace) -> int:
    from getpass import getpass

    from agatha_node.shortcut import set_token

    team, _ = home.load().team(args.team)
    token = getpass("Shortcut API token: ") if sys.stdin.isatty() else sys.stdin.read()
    set_token(home, team, token)
    out(f"Shortcut token stored for team {team} in {home.shortcut_token_path(team)} (0600)")
    out("pick and import stories in the web: Settings > Integrations > Shortcut")
    return OK


def cmd_shortcut_map(home: Home, args: argparse.Namespace) -> int:
    config = home.load()
    team, team_config = config.team(args.team)
    if not args.epic.isdigit():
        raise ConfigError(f"--epic {args.epic!r} is not a Shortcut epic id")
    with TeamNode(home, team, config) as node:
        doc = fresh_state(node).doc
    initiative = resolve(args.initiative, doc["initiatives"], "initiative")
    if doc["initiatives"][initiative].get("state") == "cancelled":
        raise ConfigError(f"initiative {initiative} is cancelled")
    team_config.shortcut_epics[str(int(args.epic))] = initiative
    home.save(config)
    title = doc["initiatives"][initiative]["title"]
    out(f"Shortcut epic {int(args.epic)} -> initiative {initiative} ({title}) in team {team}")
    return OK


def cmd_shortcut_unmap(home: Home, args: argparse.Namespace) -> int:
    config = home.load()
    team, team_config = config.team(args.team)
    if team_config.shortcut_epics.pop(args.epic, None) is None:
        raise ConfigError(f"Shortcut epic {args.epic} is not mapped in team {team}")
    home.save(config)
    out(f"Shortcut epic {args.epic} unmapped in team {team}; its tasks stay")
    return OK


def cmd_relay_set(home: Home, args: argparse.Namespace) -> int:
    from agatha_node.relay import check_relay_url

    config = home.load()
    team, team_config = config.team(args.team)
    team_config.relay = check_relay_url(args.url)
    home.save(config)
    out(f"team {team}: `agatha serve` subscribes to the relay at {team_config.relay}")
    out("git stays the source of truth: the log sync goes on, less often while subscribed")
    return OK


def _account_report(team: str, synced: Any) -> None:
    out(
        f"team {team}: {synced.kept} draft(s) kept by your account at {synced.origin} "
        f"({len(synced.pushed)} pushed, {len(synced.arrived)} arrived, "
        f"{len(synced.left)} signed or discarded there)"
    )


def cmd_account_set(home: Home, args: argparse.Namespace) -> int:
    from agatha_node import account

    config = home.load()
    team, team_config = config.team(args.team)
    with TeamNode(home, team, config) as node:
        origin = account.check_account_origin(args.origin, fresh_state(node).doc)
        try:
            synced = account.sync(node, origin=origin)
        except account.AccountError as exc:
            raise ConfigError(f"{exc}; nothing changed") from exc
    team_config.account = origin
    home.save(config)
    _account_report(team, synced)
    out(f"sign them at {origin}/sign, on any device signed in to your account")
    return OK


def cmd_account_sync(home: Home, args: argparse.Namespace) -> int:
    from agatha_node import account

    config = home.load()
    team, _ = config.team(args.team)
    with TeamNode(home, team, config) as node:
        try:
            synced = account.sync(node)
        except account.AccountError as exc:
            raise ConfigError(str(exc)) from exc
    _account_report(team, synced)
    return OK


def cmd_account_off(home: Home, args: argparse.Namespace) -> int:
    config = home.load()
    team, team_config = config.team(args.team)
    origin, team_config.account = team_config.account, None
    home.save(config)
    with drafts.team_lock(home, team):
        for draft in drafts.person_drafts(home, team, team_config.person):
            if draft.kept_by is not None:
                drafts.remove(home, draft)
                drafts.adopt(home, team, draft.body, draft.created_ms)
    out(f"team {team}: drafts stay on this node; those kept by {origin} stay there too")
    return OK


def cmd_relay_off(home: Home, args: argparse.Namespace) -> int:
    config = home.load()
    team, team_config = config.team(args.team)
    team_config.relay = None
    home.save(config)
    out(f"team {team}: no relay; events travel through git only")
    return OK


def cmd_shortcut_poll(home: Home, args: argparse.Namespace) -> int:
    from agatha_node.shortcut import poll_team, read_token

    team, _ = home.load().team(args.team)
    if read_token(home, team) is None:
        raise ConfigError(f"no Shortcut token for team {team}; run `agatha shortcut token`")
    report = poll_team(home, team)
    if report is None:
        out(
            f"team {team}: no Shortcut epic mapped (`agatha shortcut map`) and no imported "
            "story accepted (Settings > Integrations > Shortcut); nothing to poll"
        )
        return OK
    out(report.describe())
    return OK


def cmd_shortcut_record(home: Home, args: argparse.Namespace) -> int:
    from datetime import UTC, datetime

    from agatha_shortcut import ShortcutClient
    from agatha_shortcut.record import dumps, record_epic

    from agatha_node.shortcut import read_token

    team, _ = home.load().team(args.team)
    token = read_token(home, team)
    if token is None:
        raise ConfigError(f"no Shortcut token for team {team}; run `agatha shortcut token`")
    if not args.epic.isdigit() or (args.probe_labels and not args.probe_labels.isdigit()):
        raise ConfigError("--epic and --probe-labels take Shortcut ids")
    recorded_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    probe = int(args.probe_labels) if args.probe_labels else None
    with ShortcutClient(token) as client:
        doc = record_epic(client, int(args.epic), recorded_at, probe)
    text = dumps(doc, token)  # raises before anything is written if the token is in it
    Path(args.output).write_text(text, encoding="utf-8")
    out(f"recorded {len(doc['stories'])} stories of epic {args.epic} to {args.output}")
    out(f"labels_semantics: {doc['labels_semantics']}")
    if doc["labels_semantics"] == "merge":
        out(f"`labels` adds: remove the label agatha:probe from story {probe} by hand")
    return OK


# -- ClickUp connector (decision 0188) ------------------------------------------


def cmd_clickup_token(home: Home, args: argparse.Namespace) -> int:
    from getpass import getpass

    from agatha_node.clickup import set_token

    team, _ = home.load().team(args.team)
    token = getpass("ClickUp API token: ") if sys.stdin.isatty() else sys.stdin.read()
    set_token(home, team, token)
    out(f"ClickUp token stored for team {team} in {home.clickup_token_path(team)} (0600)")
    out("pick and import tasks in the web: Settings > Integrations > ClickUp")
    return OK


def cmd_clickup_poll(home: Home, args: argparse.Namespace) -> int:
    from agatha_node.clickup import poll_team, read_token

    team, _ = home.load().team(args.team)
    if read_token(home, team) is None:
        raise ConfigError(f"no ClickUp token for team {team}; run `agatha clickup token`")
    report = poll_team(home, team)
    out("no imported ClickUp task to follow" if report is None else report.describe())
    return OK


def cmd_clickup_record(home: Home, args: argparse.Namespace) -> int:
    from datetime import UTC, datetime

    from agatha_clickup.record import dumps, record_list

    from agatha_node.clickup import default_client, read_token

    team, _ = home.load().team(args.team)
    token = read_token(home, team)
    if token is None:
        raise ConfigError(f"no ClickUp token for team {team}; run `agatha clickup token`")
    recorded_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    with default_client(token) as client:
        client.budget = 200  # every page of the list, and the probes
        doc = record_list(client, args.workspace, args.space, args.list, recorded_at)
    text = dumps(doc, token)  # raises before anything is written if the token is in it
    Path(args.output).write_text(text, encoding="utf-8")
    out(f"recorded {len(doc['tasks'])} tasks of list {args.list} to {args.output}")
    out(f"probes: {json.dumps(doc['probes'], sort_keys=True)}")
    return OK


def cmd_sync(home: Home, args: argparse.Namespace) -> int:
    from agatha_node.gateway import flush_outboxes

    flushed = flush_outboxes(home, args.team)
    with TeamNode(home, args.team) as node:
        text = describe_sync(node.sync())
    out(text + (f"; {flushed} queued drafts emitted" if flushed else ""))
    return OK


def gateway_here(home: Home, team: str | None, path: str | None) -> Gateway:
    from agatha_node.gateway import Gateway, find_repo

    return Gateway(home, team, find_repo(path or "."))


def cmd_session_start(home: Home, args: argparse.Namespace) -> int:
    from agatha_node import session

    gateway = gateway_here(home, args.team, args.path)
    agent = session.agent_from_env(os.environ)  # run from an agent's shell: its own state
    try:
        started = session.start(gateway, args.task, args.tool, args.trace_level, agent)
    except session.SessionError as exc:
        err(str(exc))
        return FAILED
    finally:
        gateway.close()
    out(f"session {started.id} started on task {args.task} at trace level {started.trace_level}")
    if gateway.repo is None:
        out("not in a linked repository: set AGATHA_SESSION for the commit trailer")
    return OK


def cmd_session_end(home: Home, args: argparse.Namespace) -> int:
    from agatha_node import session

    summary = args.summary or ""
    if args.summary_file:
        summary = Path(args.summary_file).read_text(encoding="utf-8")
    gateway = gateway_here(home, args.team, args.path)
    try:
        if args.session:
            with gateway.node() as node:
                target = resolve(args.session, node.state().doc["sessions"], "session")
            ended: session.Ended | None = session.end_by_id(gateway, target, args.tool, summary)
        else:
            agent = session.agent_from_env(os.environ)
            ended = session.end(gateway, args.tool, summary, agent)
    except session.SessionError as exc:
        err(str(exc))
        return USAGE
    finally:
        gateway.close()
    if ended is None:
        out("no current session")
    elif ended.summary == "none":
        out(f"session {ended.id} ended")
    else:
        out(f"session {ended.id} ended; summary {ended.summary}")
    return OK


def plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def cmd_content_status(home: Home, args: argparse.Namespace) -> int:
    from agatha_node.content import Content

    with TeamNode(home, args.team) as node:
        content = Content(node, node.state().doc)
        rows = content.status()
        if not content.can_write():
            out("this node's encryption key is not registered: `agatha key register --encryption`")
    if not rows:
        out("no separable content on this node")
    for row in rows:
        if row["suppressed"]:
            state = "SUPPRESSED, files still on this node: run `agatha sync`"
        else:
            state = "readable here" if row["readable"] else "not readable here"
        scope = row["scope"] if row["scope"] in ("team", "?") else drafts.short_id(row["scope"])
        out(
            f"{row['key_scope']}  scope {scope}  {plural(row['blobs'], 'blob')}, "
            f"{plural(row['wraps'], 'wrap')}, {state}"
        )
    return OK


def cmd_mcp(home: Home, args: argparse.Namespace) -> int:
    from agatha_node import session
    from agatha_node.gateway import Gateway, find_repo
    from agatha_node.mcp_server import build_server

    home.load()
    repo = find_repo(args.path or ".")  # only for clients without roots

    def gateway() -> Gateway:
        return Gateway(home, args.team, repo)

    agent = session.agent_from_env(os.environ)
    build_server(gateway, args.tool, agent, os.getppid()).run()
    return OK


def cmd_hook(home: Home, args: argparse.Namespace) -> int:
    from agatha_node import hooks

    if args.tool == "git":
        if args.event == "commit-msg":
            if not args.args or hooks.commit_msg_has_trailer(Path(args.args[0])):
                return OK
            err("this repository requires an Agatha-Session trailer: run `agatha session start`")
            return FAILED
        try:
            if args.event == "prepare-commit-msg" and args.args:
                hooks.prepare_commit_msg(Path(args.args[0]), dict(os.environ))
        except Exception:
            hooks.log_failure(home, f"git {args.event}")
        return OK
    try:
        output = hooks.run_claude_code(home, args.event, sys.stdin.read())
        if output:
            out(output)
    except Exception:
        hooks.log_failure(home, f"{args.tool} {args.event}")
    return OK  # a hook never blocks the agent


def cmd_hooks_install(home: Home, args: argparse.Namespace) -> int:
    from agatha_node import hooks
    from agatha_node.gateway import find_repo

    repo = find_repo(args.path)
    if repo is None:
        err("not a linked repository; run `agatha repo link` first")
        return USAGE
    if args.project is not None:
        home.load().team(args.project)
    if args.tool == "claude-code":
        installed = hooks.install_claude_code(repo, args.command, which("claude"), args.project)
        return report_claude_code(installed)
    if args.tool == "git":
        try:
            written = hooks.install_git(repo, args.enforce)
        except hooks.HookConflict as exc:
            err(str(exc))
            return USAGE
    else:
        err(f"hooks for {args.tool} are not supported yet; use `agatha mcp` and the git hooks")
        return USAGE
    for path in written:
        out(f"wrote {path}")
    return OK


def report_claude_code(result: ClaudeCodeInstall) -> int:
    for path in result.written:
        out(f"wrote {path}")
    if result.mcp_registered:
        out("registered the agatha MCP server in Claude Code's local scope")
        return OK
    if result.mcp_error:
        err(f"claude mcp add failed: {result.mcp_error}")
        err(f"register the agatha MCP server with:\n  {result.mcp_command}")
        return FAILED
    out("the claude CLI is not on PATH; register the agatha MCP server with:")
    out(f"  {result.mcp_command}")
    return OK


def cmd_state(home: Home, args: argparse.Namespace) -> int:
    with TeamNode(home, args.team) as node:
        try:
            state = node.state(at=args.at)
        except ValueError as exc:
            err(str(exc))
            return USAGE
    out(state.to_json() if args.canonical else json.dumps(state.doc, indent=2, sort_keys=True))
    return OK


def linked_paths(node: TeamNode, path: str | None) -> list[Path]:
    if path is not None:
        return [repo_root(Path(path))]
    if not node.team_config.repos:
        raise ConfigError(f"no repositories linked to team {node.team}; run `agatha repo link`")
    return [Path(p) for p in node.team_config.repos]


def since_option(args: argparse.Namespace) -> str | None:
    if args.since is None:
        return None
    try:
        return parse_since(args.since)
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc


def cmd_ingest_git(home: Home, args: argparse.Namespace) -> int:
    report = IngestReport()
    since = since_option(args)
    with TeamNode(home, args.team) as node:
        ingestor = Ingestor(node)
        ingestor.retry_deferred(report)
        for path in linked_paths(node, args.path):
            ingestor.git_repo(path, report, since=since)
            link = read_link(path)
            if not args.no_forge and link.forge == "github":
                ingestor.github_repo(link, report, path, since=since)
        node.refresh()
    out(report.describe())
    return OK


def cmd_ingest_ci(home: Home, args: argparse.Namespace) -> int:
    report = IngestReport()
    since = since_option(args)
    with TeamNode(home, args.team) as node:
        ingestor = Ingestor(node)
        for path in linked_paths(node, args.path):
            ingestor.ci_repo(read_link(path), report, since=since)
        node.refresh()
    out(report.describe())
    return OK


def cmd_ingest_deploy(home: Home, args: argparse.Namespace) -> int:
    repo = check_slug(args.repo)
    report = IngestReport()
    with TeamNode(home, args.team) as node:
        path = repo_root(Path(args.path)) if args.path else None
        if path is None:
            path = next(
                (Path(p) for p in node.team_config.repos if read_link(Path(p)).repo == repo), None
            )
        Ingestor(node).deploy(repo, args.commit, args.env, path, report)
        node.refresh()
    out(report.describe())
    return OK


def cmd_ingest_sarif(home: Home, args: argparse.Namespace) -> int:
    repo = check_slug(args.repo)
    found = scanner.find(args.scanner)
    path = Path(args.file)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    argv = ["sarif", "--in", str(path), "--repo", repo, "--commit", args.commit]
    if args.baseline:
        argv += ["--baseline", args.baseline]
    if args.source:
        argv += ["--source", args.source]
    try:
        output = scanner.run(found, *argv)
        payload = json.loads(output.stdout)
    except scanner.ScannerError as exc:
        err(str(exc))
        return FAILED
    except ValueError:
        err(f"{found} printed no JSON payload")
        return FAILED
    for line in output.notes:
        err(line)
    report = IngestReport()
    with TeamNode(home, args.team) as node:
        task = resolve(args.task, node.state().doc["tasks"], "task") if args.task else None
        notes = Ingestor(node).analysis(payload, raw, report, run=args.run, task=task)
        node.refresh()
    out(report.describe())
    for note in notes:
        out(note)
    return OK


def cmd_metrics(home: Home, args: argparse.Namespace) -> int:
    try:
        offset = (
            metrics.parse_utc_offset(args.utc_offset)
            if args.utc_offset is not None
            else metrics.local_utc_offset()
        )
        first = metrics.parse_day(args.from_day) if args.from_day else None
        last = metrics.parse_day(args.to_day) if args.to_day else day_of(wall_ms(), offset)
    except ValueError as exc:
        err(str(exc))
        return USAGE
    if first is not None and first > last:
        err(f"--from {args.from_day} is after --to {metrics.iso_day(last)}")
        return USAGE
    notes: Path | None = metrics.DEFAULT_NOTES
    if args.notes is not None:
        notes = Path(args.notes)
        if not notes.is_file():
            err(f"no notes file {notes}")
            return USAGE
    elif not metrics.DEFAULT_NOTES.is_file():
        notes = None
    with TeamNode(home, args.team) as node:
        doc = metrics.report(
            node,
            first_day=first,
            last_day=last,
            utc_offset_minutes=offset,
            notes=notes,
            hooks_log=home.root / "hooks.log",
        )
    if args.format == "json":
        out(json.dumps(doc, indent=2, sort_keys=True))
    else:
        out(metrics.markdown(doc).rstrip("\n"))
    return OK


def graph_summary(root: Path, commit: str, args: argparse.Namespace) -> dict[str, Any] | None:
    """The dependency summary of `root` at `commit`; None once the error is printed."""
    binary = scanner.find(args.scanner)
    try:
        graph, notes = baseline.graph_at(binary, root, commit, args.setup, args.bin_dir)
    except baseline.BaselineError as exc:
        err(str(exc))
        return None
    for note in notes:
        err(note)
    try:
        roots = baseline.module_roots_at(root, commit)
    except baseline.BaselineError as exc:
        err(str(exc))
        return None
    summary = baseline.summarize(graph, args.top, roots)
    summary["repo"] = origin_slug(root) or root.name
    summary["commit"] = commit
    return summary


def cmd_baseline_graph(home: Home, args: argparse.Namespace) -> int:
    root = repo_root(Path(args.repo or "."))
    commit = gates.full_commit(root, args.commit)
    summary = graph_summary(root, commit, args)
    if summary is None:
        return FAILED
    target = Path(args.out) if args.out else baseline.default_out(root)
    md = baseline.write(summary, target)
    err(f"wrote {target} and {md}")
    if args.json:
        out(json.dumps(summary, indent=2, sort_keys=True))
    else:
        out(baseline.markdown(summary).rstrip("\n"))
    return OK


def link_for_baseline(home: Home, team_id: str | None, root: Path, slug: str | None) -> RepoLink:
    """`repo link` of the repository at `root`, kept when it is linked to this team
    already; a link to another team is not overwritten."""
    config = home.load()
    team, team_config = config.team(team_id)
    try:
        current: RepoLink | None = read_link(root)
    except ConfigError:
        current = None
    if current is not None and current.team != team:
        raise ConfigError(f"{root} is linked to team {current.team}, not {team}")
    if current is None or (slug is not None and check_slug(slug) != current.repo):
        found = slug or origin_slug(root)
        if found is None:
            raise ConfigError("cannot derive the repo from `origin`; pass --slug host/owner/name")
        current = RepoLink(team=team, repo=check_slug(found))
        target = write_link(root, current)
        out(f"linked {root} as {current.repo} in team {team} ({target})")
    if str(root) not in team_config.repos:
        team_config.repos.append(str(root))
        home.save(config)
    return current


def cmd_baseline(home: Home, args: argparse.Namespace) -> int:
    """A pilot's baseline in one command (decision 0138): `repo link`, the history
    since a date (`ingest git` and `ingest ci --since`), the dependency summary
    (`baseline graph`) and the change report of the period (`report changes`)."""
    if args.since is None or args.out is None:
        err("agatha baseline needs --repo, --since DATE and --out DIR (or a command: graph)")
        return USAGE
    try:
        offset = metrics.parse_utc_offset(args.utc_offset)
        since = parse_since(args.since)
        first = metrics.parse_day(since[:10])
        last = metrics.parse_day(args.to_day) if args.to_day else day_of(wall_ms(), offset)
    except ValueError as exc:
        err(str(exc))
        return USAGE
    if first > last:
        err(f"--since {args.since} is after --to {metrics.iso_day(last)}")
        return USAGE
    root = repo_root(Path(args.repo or "."))
    commit = gates.full_commit(root, args.commit)
    scanner.find(args.scanner)  # before importing anything: a missing scanner fails first
    link = link_for_baseline(home, args.team, root, args.slug)

    imported: list[tuple[str, str]] = []
    with TeamNode(home, link.team) as node:
        ingestor = Ingestor(node)
        report = IngestReport()
        ingestor.git_repo(root, report, since=since)
        github = not args.no_forge and link.forge == "github"
        if github:
            ingestor.github_repo(link, report, root, since=since)
        imported.append(("Git and pull requests", report.describe()))
        if github:
            report = IngestReport()
            ingestor.ci_repo(link, report, since=since)
            imported.append(("CI", report.describe()))
        else:
            imported.append(("CI", "not imported (--no-forge or not on GitHub)"))
        node.refresh()
    for source, text in imported:
        out(f"{source}: {text}")

    summary = graph_summary(root, commit, args)
    if summary is None:
        return FAILED
    summary["repo"] = link.repo
    graph = baseline.default_out(root)
    baseline.write(summary, graph)
    out(f"dependency summary: {len(summary['modules'])} modules, {graph}")

    with TeamNode(home, link.team) as node:
        changes = change_report.changes(node, Window(first, last, offset), [link.repo])
    doc = baseline.document(
        repo=link.repo, team=link.team, since=since, imported=imported, summary=summary,
        changes=changes,
    )  # fmt: skip
    written = baseline.write_document(doc, Path(args.out))
    out(
        f"{len(changes['changes'])} changes merged from {metrics.iso_day(first)} to "
        f"{metrics.iso_day(last)}; {len(doc['rules'])} candidate rules"
    )
    out("wrote " + ", ".join(str(p) for p in written))
    out(baseline.NEXT_STEP)
    return OK


def cmd_report_changes(home: Home, args: argparse.Namespace) -> int:
    try:
        offset = (
            metrics.parse_utc_offset(args.utc_offset)
            if args.utc_offset is not None
            else metrics.local_utc_offset()
        )
        first, last = metrics.parse_day(args.from_day), metrics.parse_day(args.to_day)
    except ValueError as exc:
        err(str(exc))
        return USAGE
    if first > last:
        err(f"--from {args.from_day} is after --to {args.to_day}")
        return USAGE
    try:
        repos = sorted({check_slug(r) for r in args.repo}) if args.repo else None
    except ConfigError as exc:
        err(str(exc))
        return USAGE
    output = Path(args.output) if args.output else None
    if args.format == "pdf" and output is None and sys.stdout.isatty():
        err("a PDF is not printed on a terminal: pass --output FILE or redirect stdout")
        return USAGE
    with TeamNode(home, args.team) as node:
        doc = change_report.changes(node, Window(first, last, offset), repos)
    if args.format == "json":
        data = (json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    elif args.format == "md":
        data = change_report.markdown(doc).encode()
    else:
        data = change_report.pdf(doc)
    if output is not None:
        output.write_bytes(data)
        err(f"wrote {output} ({len(doc['changes'])} changes)")
    else:
        sys.stdout.flush()
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
    return OK


def cmd_verify(home: Home, args: argparse.Namespace) -> int:
    with TeamNode(home, args.team) as node:
        report = verify(node, repair=args.repair)
    out(report.describe())
    return OK if report.ok else FAILED


def cmd_hosted(home: Home, args: argparse.Namespace) -> int:
    """`hosted`: turn hosted mode on (`--origin`) or off (`--off`), or show it
    (docs/decisions/0139)."""
    config = home.load()
    if args.origin is not None and args.off:
        err("pass --origin or --off, not both")
        return USAGE
    if args.origin is not None:
        check_hosted_origin(args.origin)
        config.hosted = args.origin
        home.save(config)
    elif args.off:
        config.hosted = None
        home.save(config)
    if config.hosted is None:
        out("hosted mode is off: this node acts for its own person")
    else:
        out(
            f"hosted mode is on at {config.hosted}: people sign in there with a passkey; "
            "each team needs the origin among its WebAuthn origins (`agatha team origin --add`)"
        )
    return OK


def cmd_serve(home: Home, args: argparse.Namespace) -> int:
    from agatha_node.serve import serve, web_dir

    config = home.load()
    web = web_dir(args.web_dir)
    ingest = f"ingest every {args.ingest_interval:g} s" if args.ingest_interval else "no ingestion"
    out(f"serving on http://localhost:{args.port} (sync every {args.sync_interval:g} s, {ingest})")
    if config.hosted is not None:
        out(f"hosted mode: people sign in with a passkey at {config.hosted}")
    if web is None:
        out("no web app (build web/ or pass --web-dir): passkey pages are not served")
    else:
        out(f"web app from {web}")
    serve(home, args.port, args.sync_interval, web, args.ingest_interval)
    return OK


# -- parser -------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agatha", description="Agatha node.")
    parser.add_argument(
        "--version",
        action="version",
        version=f"agatha {__version__} (core {agatha_core.__version__})",
    )
    parser.add_argument("--home", help="node home (default: $AGATHA_HOME or ~/.agatha)")
    sub = parser.add_subparsers(title="commands", metavar="COMMAND")

    def command(
        name: str,
        handler: Handler,
        help_text: str,
        parent: argparse._SubParsersAction[argparse.ArgumentParser] = sub,
    ) -> argparse.ArgumentParser:
        p = parent.add_parser(name, help=help_text, description=help_text)
        p.set_defaults(func=handler)
        return p

    def team_option(p: argparse.ArgumentParser, select: bool = True) -> None:
        p.add_argument(
            "--project", "--team", dest="team",
            help=f"project id (default: ${PROJECT_ENV}, the repository's .agatha/repo.toml, "
            "else the only project on this node)",
        )  # fmt: skip
        # `main` resolves the project before the command runs (spec 08); a command
        # that resolves it per call (the MCP server) opts out.
        p.set_defaults(select_project=select)

    def baseline_options(p: argparse.ArgumentParser) -> None:
        p.add_argument("--top", type=int, default=baseline.TOP, help="edges and rules listed")
        p.add_argument("--scanner", help="agatha-scan binary (default: $AGATHA_SCAN, else PATH)")
        p.add_argument(
            "--setup", metavar="CMD",
            help="shell command run in the temporary checkout before indexing, "
            "e.g. installing the locked dependencies",
        )  # fmt: skip
        p.add_argument(
            "--bin-dir", metavar="DIR",
            help="directory of the temporary checkout put first on PATH while it is indexed, "
            "e.g. .venv/bin after `uv sync`: Python imports resolve with its python3",
        )  # fmt: skip

    p = command("init", cmd_init, "create the node key and config")
    p.add_argument("--node", help="node name, n_<name> (default: random)")
    p.add_argument(
        "--key-file",
        metavar="FILE",
        help="use this node key (base64url, as in keys/<node>.ed25519; - for stdin)",
    )

    def web_options(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--port", type=int, default=DEFAULT_PORT, help="port of agatha serve (default 7340)"
        )
        p.add_argument(
            "--open",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="open the browser (default: when run in a terminal)",
        )

    team = sub.add_parser("team", help="create or join a team").add_subparsers(
        title="team commands", metavar="COMMAND", required=True
    )
    p = command(
        "create", cmd_team_create, "create a team: passkey and team.created in the browser", team
    )
    p.add_argument("--name", required=True, help="team name")
    p.add_argument("--log-remote", required=True, help="empty git repository for the team log")
    p.add_argument("--person", required=True, help="your person id in the team, e.g. p_example")
    p.add_argument("--project", "--team", dest="team", help="project id (default: tm_<name>)")
    p.add_argument(
        "--origin",
        action="append",
        help="web origin of the passkeys, repeatable (default: http://localhost:PORT)",
    )
    web_options(p)
    p = command("join", cmd_team_join, "clone a team log and import it", team)
    p.add_argument("--log-remote", required=True)
    p.add_argument("--person", required=True, help="your person id in the team")
    p.add_argument(
        "--organization", help="the project's organization (default: the one its log names)"
    )
    p = command(
        "organization",
        cmd_team_organization,
        "draft team.organization_set (admin): link the team log to its organization",
        team,
    )
    p.add_argument("--set", required=True, metavar="ORG", help="organization id, org_<slug>")
    p.add_argument(
        "--project-event", required=True, help="id of project.created in the organization log"
    )
    team_option(p)
    web_options(p)
    p = command(
        "upgrade",
        cmd_team_upgrade,
        "move the team into the organization its log names: config, keys, repo.toml",
        team,
    )
    team_option(p)
    p = command("origin", cmd_team_origin, "draft team.origin_added (admin)", team)
    p.add_argument("--add", required=True, help="the origin to add, e.g. https://app.example.com")
    team_option(p)
    web_options(p)
    p = command("rp-id", cmd_team_rp_id, "draft team.rp_id_added (admin)", team)
    p.add_argument("--add", required=True, help="the RP ID to add, e.g. agathaos.com")
    team_option(p)
    web_options(p)

    org = sub.add_parser("org", help="organizations (spec 08)").add_subparsers(
        title="org commands", metavar="COMMAND", required=True
    )
    p = command(
        "create",
        cmd_org_create,
        "create an organization: passkey and organization.created in the browser",
        org,
    )
    p.add_argument("--name", required=True, help="organization name")
    p.add_argument(
        "--log-remote", required=True, help="empty git repository for the organization log"
    )
    p.add_argument("--person", required=True, help="your person id, e.g. p_example")
    p.add_argument("--org", help="organization id (default: org_<name>)")
    p.add_argument(
        "--passkey",
        metavar="KEY",
        help="sign with this passkey, registered through this node (a key id), "
        "instead of creating one",
    )
    p.add_argument(
        "--adopt-keys",
        action="store_true",
        help="the organization uses this node's current keys: for a team on this node "
        "that will become one of its projects (spec 08, migration)",
    )
    p.add_argument(
        "--origin",
        action="append",
        help="web origin of the passkeys, repeatable (default: http://localhost:PORT)",
    )
    web_options(p)
    p = command(
        "import",
        cmd_org_import,
        "draft the people and passkeys of a team into the organization log",
        org,
    )
    p.add_argument("--from", dest="source", required=True, metavar="TEAM", help="team id")
    p.add_argument("--org", help="organization id (default: the only one on this node)")
    web_options(p)
    p = command(
        "replicate",
        cmd_org_replicate,
        "draft the replicas of a person in the organization's projects on this node",
        org,
    )
    p.add_argument("--person", required=True, help="the person to bring up to date")
    p.add_argument(
        "--project",
        action="append",
        help="a project, repeatable (default: every project of the organization on this node)",
    )
    p.add_argument("--org", help="organization id (default: the only one on this node)")
    web_options(p)

    project = sub.add_parser("project", help="projects of an organization").add_subparsers(
        title="project commands", metavar="COMMAND", required=True
    )
    p = command(
        "create",
        cmd_project_create,
        "draft project.created and the project's log (admin of the organization)",
        project,
    )
    p.add_argument("--name", required=True, help="project name")
    p.add_argument(
        "--repo",
        required=True,
        action="append",
        help="a code repository, e.g. github.com/acme/api; repeatable or comma-separated",
    )
    p.add_argument("--org", help="organization id (default: the only one on this node)")
    p.add_argument("--project", help="project id of a new log (default: tm_<name>)")
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--log-remote", help="empty git repository for a new project log")
    where.add_argument(
        "--team", dest="existing", metavar="TEAM", help="an existing team log on this node"
    )
    web_options(p)

    key = sub.add_parser("key", help="key registration").add_subparsers(
        title="key commands", metavar="COMMAND", required=True
    )
    p = command(
        "register", cmd_key_register, "draft key.registered: this node's keys, or a passkey", key
    )
    p.add_argument("--node", action="store_true", help="register this node's key")
    p.add_argument(
        "--encryption",
        action="store_true",
        help="register this node's encryption key (reads separable content)",
    )
    p.add_argument("--for-node", metavar="NODE", help="with --node: another node's key, e.g. n_ci")
    p.add_argument("--public-key", help="with --for-node: its public key (base64url)")
    p.add_argument(
        "--presence",
        action="store_true",
        help="register another person's passkey from their request token (admin)",
    )
    p.add_argument("--person", help="with --presence: whose passkey, e.g. p_ana")
    p.add_argument(
        "--request", metavar="TOKEN", help="with --presence: the token from `key request`"
    )
    team_option(p)
    web_options(p)
    p = command(
        "request",
        cmd_key_request,
        "create your passkey on this node and print the token an admin registers",
        key,
    )
    p.add_argument("--presence", action="store_true", help="a passkey (the only kind requested)")
    p.add_argument(
        "--new", action="store_true", help="create another passkey even if one is waiting"
    )
    p.add_argument("--person", help="on a hosted node: whose passkey, e.g. p_ana")
    team_option(p)
    web_options(p)
    p = command("revoke", cmd_key_revoke, "draft key.revoked (owner or admin)", key)
    p.add_argument("--key", required=True, help="the key id, e.g. k_p_ana_1a2b3c4d")
    team_option(p)
    web_options(p)

    rule = sub.add_parser("rule", help="rules gates enforce").add_subparsers(
        title="rule commands", metavar="COMMAND", required=True
    )
    p = command("define", cmd_rule_define, "draft rule.defined (signed by an admin)", rule)
    p.add_argument("--rule", required=True, help='the rule as JSON, e.g. {"kind": "layers", ...}')
    p.add_argument("--scope", default="team", help="team or an initiative id or prefix")
    team_option(p)
    web_options(p)
    p = command(
        "retire", cmd_rule_retire,
        "draft rule.retired: a defined rule out of force for good (signed by an admin)", rule,
    )  # fmt: skip
    p.add_argument("version", help="the rule.defined id or prefix")
    team_option(p)
    web_options(p)

    trace = sub.add_parser("trace", help="trace levels of agent sessions").add_subparsers(
        title="trace commands", metavar="COMMAND", required=True
    )
    p = command(
        "set", cmd_trace_set,
        "draft trace_level.changed: the level sessions on a scope's tasks start at", trace,
    )  # fmt: skip
    p.add_argument("--scope", default="team", help="team or an initiative id or prefix")
    p.add_argument(
        "--level", type=int, choices=(1, 2, 3), required=True,
        help="1 no session summary, 2 adds summaries, 3 adds each command, edited file and read",
    )  # fmt: skip
    team_option(p)
    web_options(p)

    gate = sub.add_parser("gate", help="gates: configure, evaluate, re-evaluate").add_subparsers(
        title="gate commands", metavar="COMMAND", required=True
    )
    p = command("configure", cmd_gate_configure, "draft gate.configured (signed by an admin)", gate)
    p.add_argument("--point", required=True, choices=("merge", "close", "deploy"))
    p.add_argument(
        "--rule", action="append", metavar="VERSION",
        help="a rule version (rule.defined or decision.proposed id or prefix); repeatable",
    )  # fmt: skip
    p.add_argument(
        "--replaces", metavar="GATE",
        help="id or prefix of a gate this one replaces: it then counts at no point",
    )  # fmt: skip
    p.add_argument("--strict", action="store_true", help="accept only the evaluators' evaluations")
    p.add_argument(
        "--evaluator", action="append", metavar="KEY",
        help="key id of a trusted evaluator node, e.g. k_ci; repeatable",
    )  # fmt: skip
    team_option(p)
    web_options(p)

    def evaluation_options(p: argparse.ArgumentParser) -> None:
        p.add_argument("--gate", help="gate id or prefix")
        target = p.add_mutually_exclusive_group()
        target.add_argument("--pr", type=int, help="pull request number (merge gates)")
        target.add_argument("--task", help="task id or prefix (close gates)")
        p.add_argument("--repo", help="code repo slug (default: the linked repository at --path)")
        p.add_argument("--path", help="checkout of the code repository (default: current one)")
        p.add_argument("--base", help="base commit: violations already there do not count")
        p.add_argument("--scanner", help="agatha-scan binary (default: $AGATHA_SCAN, else PATH)")
        p.add_argument(
            "--setup", metavar="CMD",
            help="shell command run in each temporary checkout before indexing, "
            "e.g. installing the locked dependencies",
        )  # fmt: skip
        p.add_argument(
            "--bin-dir", metavar="DIR",
            help="directory of each temporary checkout put first on PATH while it is indexed, "
            "e.g. .venv/bin after `uv sync`: Python imports resolve with its python3",
        )  # fmt: skip
        p.add_argument(
            "--indexes", metavar="DIR",
            help="keep each commit's index at DIR/<commit> and use one already there as is",
        )  # fmt: skip
        p.add_argument("--json", action="store_true", help="print the evaluation as JSON")
        team_option(p)

    p = command("eval", cmd_gate_eval, "evaluate a gate and emit gate.evaluated", gate)
    evaluation_options(p)
    p.add_argument("--head", help="evaluated commit (default: HEAD of --path)")
    p.add_argument("--dry-run", action="store_true", help="evaluate, emit nothing")
    p = command(
        "reverify", cmd_gate_reverify,
        "re-run a stored evaluation; emit it if the result differs (a dispute)", gate,
    )  # fmt: skip
    p.add_argument(
        "--evaluation",
        help="gate.evaluated id or prefix (default: the latest of --gate on the target)",
    )
    evaluation_options(p)

    initiative = sub.add_parser("initiative", help="initiatives").add_subparsers(
        title="initiative commands", metavar="COMMAND", required=True
    )
    p = command("create", cmd_initiative_create, "draft initiative.created", initiative)
    p.add_argument("--title", required=True)
    p.add_argument(
        "--repo", action="append", default=[], help="repo slug host/owner/name (repeatable)"
    )
    p.add_argument("--priority", default="1", help="integer or label (default 1)")
    team_option(p)
    web_options(p)
    p = command(
        "update", cmd_initiative_update, "draft initiative.updated carrying a new brief", initiative
    )
    p.add_argument("initiative", help="initiative id or prefix")
    p.add_argument(
        "--brief-file", required=True, metavar="FILE",
        help="the initiative's brief (Markdown; - reads stdin), encrypted for its readers",
    )  # fmt: skip
    team_option(p)
    web_options(p)

    def brief_options(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--brief-file", metavar="FILE",
            help="the task's brief: scope and acceptance criteria (Markdown; - reads stdin), "
            "encrypted for the readers of its initiative",
        )  # fmt: skip
        p.add_argument(
            "--implements", action="extend", type=comma_list, metavar="DECISION[,DECISION]",
            help="decisions the task applies (ids or prefixes): repeat it or separate with commas",
        )  # fmt: skip

    task = sub.add_parser("task", help="tasks").add_subparsers(
        title="task commands", metavar="COMMAND", required=True
    )
    p = command("create", cmd_task_create, "draft task.created", task)
    p.add_argument("--initiative", help="initiative id or prefix")
    p.add_argument("--title", help="task title (default with --from-proposal: the proposal's)")
    p.add_argument("--from-proposal", metavar="PROPOSAL", help="task.proposed id or prefix")
    brief_options(p)
    team_option(p)
    web_options(p)
    p = command(
        "update", cmd_task_update,
        "draft task.updated: its title, the decisions it implements, its brief", task,
    )  # fmt: skip
    p.add_argument("task", help="task id or prefix")
    p.add_argument("--title", help="new title")
    brief_options(p)
    p.add_argument(
        "--clear-implements", action="store_true", help="the task implements no decision"
    )
    team_option(p)
    web_options(p)

    decision = sub.add_parser(
        "decision", help="sign, reject or supersede decisions"
    ).add_subparsers(title="decision commands", metavar="COMMAND", required=True)
    p = command("sign", cmd_decision_sign, "draft decision.signed for a proposal", decision)
    p.add_argument("proposal", help="decision.proposed id or prefix")
    p.add_argument("--choice", required=True, help="alternative id, string or index")
    team_option(p)
    web_options(p)
    p = command("reject", cmd_decision_reject, "draft decision.rejected for a proposal", decision)
    p.add_argument("proposal", help="decision.proposed id or prefix")
    team_option(p)
    web_options(p)
    p = command(
        "supersede",
        cmd_decision_supersede,
        "draft decision.superseded: a new decision replaces one in force",
        decision,
    )
    p.add_argument("original", help="decision in force: id or prefix")
    p.add_argument("--by", metavar="DECISION", help="the decision that replaces it: id or prefix")
    p.add_argument("--subject", help="subject of a new proposal that replaces it")
    p.add_argument(
        "--alternative", action="append", default=[], help="alternative of the new proposal"
    )
    p.add_argument(
        "--recommended", default="0", help="recommended alternative: index (default 0) or text"
    )
    team_option(p)
    web_options(p)

    signal = sub.add_parser("signal", help="handle raised signals").add_subparsers(
        title="signal commands", metavar="COMMAND", required=True
    )
    p = command("handle", cmd_signal_handle, "draft signal.handled for a raised signal", signal)
    p.add_argument("signal", help="signal.raised id or prefix")
    p.add_argument("--action", required=True, help="what was done about it")
    team_option(p)
    web_options(p)

    queue = sub.add_parser("queue", help="queues: show, propose, verify, confirm").add_subparsers(
        title="queue commands", metavar="COMMAND", required=True
    )
    p = command("show", cmd_queue_show, "a person's computed order, proposals and queue", queue)
    p.add_argument("--person", help="person id (default: this node's person)")
    team_option(p)
    p = command("propose", cmd_queue_propose, "propose this node's person's queue if due", queue)
    team_option(p)
    p = command("verify", cmd_queue_verify, "recompute a queue proposal from its basis", queue)
    p.add_argument("proposal", help="queue.proposed id or prefix")
    team_option(p)
    p = command("confirm", cmd_queue_confirm, "draft queue.confirmed for a proposal", queue)
    p.add_argument("proposal", help="queue.proposed id or prefix")
    p.add_argument("--order", help="the proposal's tasks in a new order: ids or prefixes, comma")
    p.set_defaults(what="queue")
    team_option(p)
    web_options(p)
    p = command("dismiss", cmd_proposal_dismiss, "draft proposal.dismissed for a proposal", queue)
    p.add_argument("proposal", help="queue.proposed id or prefix")
    p.set_defaults(what="queue")
    team_option(p)
    web_options(p)

    dependency = sub.add_parser(
        "dependency", help="dependencies: confirm, withdraw, dismiss, overlaps"
    ).add_subparsers(title="dependency commands", metavar="COMMAND", required=True)
    for name, handler, text in (
        ("confirm", cmd_dependency_confirm, "draft dependency.confirmed"),
        ("dismiss", cmd_dependency_dismiss, "draft proposal.dismissed for dependencies"),
    ):
        p = command(name, handler, f"{text}: one or several, an initiative's or all", dependency)
        p.add_argument("proposals", nargs="*", help="dependency.proposed ids or prefixes")
        p.add_argument(
            "--initiative", help="the open dependency proposals of an initiative (id or prefix)"
        )
        p.add_argument(
            "--all", action="store_true", help="every open dependency proposal you may act on"
        )
        p.add_argument(
            "--proposed-by",
            help="with --initiative or --all: only proposals by this agent tool, person or node",
        )
        p.set_defaults(what="dependency")
        team_option(p)
        web_options(p)
    p = command("withdraw", cmd_dependency_withdraw, "draft dependency.withdrawn", dependency)
    p.add_argument("proposal", help="dependency.proposed id or prefix")
    p.set_defaults(what="dependency")
    team_option(p)
    web_options(p)
    p = command(
        "overlaps",
        cmd_dependency_overlaps,
        "propose dependencies of this node's person's queued tasks through shared files",
        dependency,
    )
    team_option(p)

    person = sub.add_parser("person", help="persons").add_subparsers(
        title="person commands", metavar="COMMAND", required=True
    )
    p = command("add", cmd_person_add, "draft person.added (signed by an admin)", person)
    p.add_argument("--person", required=True, help="id of the new person, p_<name>")
    p.add_argument("--name", required=True, help="their display name")
    team_option(p)
    web_options(p)

    role = sub.add_parser("role", help="roles").add_subparsers(
        title="role commands", metavar="COMMAND", required=True
    )
    p = command("grant", cmd_role_grant, "draft role.granted", role)
    p.add_argument(
        "--role", required=True, choices=("admin", "decider", "dev", "observer", "client")
    )
    p.add_argument("--person", help="person id (default: yours)")
    p.add_argument(
        "--scope",
        help="an initiative id or prefix (default: the whole log, team or organization)",
    )
    team_option(p)
    web_options(p)

    p = command("sign", cmd_sign, "list drafts waiting for a signature and print the page URL")
    web_options(p)
    p = command("inbox", cmd_inbox, "count your open inbox items and print the inbox URL")
    p.add_argument(
        "--project", "--team", dest="team", help="one project (default: every project on this node)"
    )
    web_options(p)
    p = command("settings", cmd_settings, "print the URL of the members, roles and passkeys page")
    web_options(p)
    p = command("open", cmd_open, "print a one-use URL of a web page: a page or an entity's")
    p.add_argument(
        "page", nargs="?", default="inbox",
        help=f"{', '.join(PAGES)} (default inbox), or a task, decision or initiative id or prefix",
    )  # fmt: skip
    team_option(p)
    web_options(p)

    repo = sub.add_parser("repo", help="linked repositories").add_subparsers(
        title="repo commands", metavar="COMMAND", required=True
    )
    p = command("link", cmd_repo_link, "write .agatha/repo.toml for a repository", repo)
    p.add_argument("--path", default=".", help="repository path (default: current directory)")
    p.add_argument("--repo", help="slug host/owner/name (default: from the origin remote)")
    team_option(p)

    p = command("sync", cmd_sync, "pull the log, import new events, push local events")
    team_option(p)

    ingest = sub.add_parser(
        "ingest", help="record facts from git, GitHub, deploys and analyzers"
    ).add_subparsers(title="ingest commands", metavar="COMMAND", required=True)
    p = command("git", cmd_ingest_git, "commits with Agatha-Session trailers and PRs", ingest)
    p.add_argument("--path", help="one linked repository (default: all linked)")
    p.add_argument(
        "--since",
        help="import from this date (YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ, UTC), ignoring the "
        "cursors: commits since it, and the PRs updated since it less those merged before it",
    )
    p.add_argument("--no-forge", action="store_true", help="local git only, no GitHub API")
    team_option(p)
    p = command("ci", cmd_ingest_ci, "completed GitHub Actions runs as CI evidence", ingest)
    p.add_argument("--path", help="one linked repository (default: all linked)")
    p.add_argument(
        "--since",
        help="list runs created since this date (YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ, UTC), "
        "ignoring the cursor (a re-run keeps its run's creation date)",
    )
    team_option(p)
    p = command("deploy", cmd_ingest_deploy, "record a deployment of a commit", ingest)
    p.add_argument("--repo", required=True, help="repo slug host/owner/name")
    p.add_argument("--commit", required=True, help="deployed commit sha")
    p.add_argument("--env", required=True, help="environment, for example prod")
    p.add_argument("--path", help="local clone, to include merged PRs (default: linked repo)")
    team_option(p)
    p = command("sarif", cmd_ingest_sarif, "a SARIF 2.1.0 log as analysis evidence", ingest)
    p.add_argument("--file", required=True, help="the SARIF 2.1.0 log")
    p.add_argument("--repo", required=True, help="analyzed repo slug host/owner/name")
    p.add_argument("--commit", required=True, help="analyzed commit sha (full)")
    p.add_argument("--run", type=int, help="id of the GitHub Actions run that produced the log")
    p.add_argument(
        "--task", help="the analysis is for this task (id or prefix): links the evidence"
    )
    p.add_argument("--baseline", help="SARIF of the same analyzer on the base commit, for `new`")
    p.add_argument("--source", help="analyzer name in threshold rules (default: from the log)")
    p.add_argument("--scanner", help="agatha-scan binary (default: $AGATHA_SCAN, else PATH)")
    team_option(p)

    relay = sub.add_parser(
        "relay", help="a server that relays new events between nodes within seconds"
    ).add_subparsers(title="relay commands", metavar="COMMAND", required=True)
    p = command("set", cmd_relay_set, "subscribe this node to a server's relay", relay)
    p.add_argument("url", help="the server's origin, such as https://app.example.com")
    team_option(p)
    p = command("off", cmd_relay_off, "stop using a relay", relay)
    team_option(p)

    account = sub.add_parser(
        "account", help="your hosted account keeps your drafts: sign them on any device"
    ).add_subparsers(title="account commands", metavar="COMMAND", required=True)
    p = command("set", cmd_account_set, "push your drafts to your hosted account", account)
    p.add_argument("origin", help="the hosted origin, such as https://app.example.com")
    team_option(p)
    p = command("sync", cmd_account_sync, "push your drafts and fetch the account's now", account)
    team_option(p)
    p = command("off", cmd_account_off, "keep your drafts on this node only", account)
    team_option(p)

    shortcut = sub.add_parser(
        "shortcut",
        help="Shortcut connector: mapped epics or stories picked in the web, state as labels",
    ).add_subparsers(title="shortcut commands", metavar="COMMAND", required=True)
    p = command("token", cmd_shortcut_token, "store the Shortcut API token (stdin)", shortcut)
    team_option(p)
    p = command(
        "map", cmd_shortcut_map, "import a Shortcut epic's stories into an initiative", shortcut
    )
    p.add_argument("--epic", required=True, help="Shortcut epic id")
    p.add_argument("--initiative", required=True, help="initiative id or prefix")
    team_option(p)
    p = command("unmap", cmd_shortcut_unmap, "stop importing a Shortcut epic", shortcut)
    p.add_argument("--epic", required=True, help="Shortcut epic id")
    team_option(p)
    p = command(
        "poll", cmd_shortcut_poll, "import stories, follow edits and write labels once", shortcut
    )
    team_option(p)
    p = command(
        "record", cmd_shortcut_record, "record an epic's stories as a test fixture", shortcut
    )
    p.add_argument("--epic", required=True, help="Shortcut epic id")
    p.add_argument("--output", "-o", required=True, metavar="FILE", help="fixture file to write")
    p.add_argument(
        "--probe-labels",
        metavar="STORY",
        help="also find whether PUT labels replaces or adds, by writing on this story",
    )
    team_option(p)

    clickup = sub.add_parser(
        "clickup", help="ClickUp connector: tasks picked in the web, then their edits"
    ).add_subparsers(title="clickup commands", metavar="COMMAND", required=True)
    p = command("token", cmd_clickup_token, "store the ClickUp API token (stdin)", clickup)
    team_option(p)
    p = command("poll", cmd_clickup_poll, "follow the edits of imported tasks once", clickup)
    team_option(p)
    p = command("record", cmd_clickup_record, "record a list's tasks as a test fixture", clickup)
    p.add_argument("--workspace", required=True, help="ClickUp workspace (team) id")
    p.add_argument("--space", required=True, help="ClickUp space id")
    p.add_argument("--list", required=True, help="ClickUp list id")
    p.add_argument("--output", "-o", required=True, metavar="FILE", help="fixture file to write")
    team_option(p)

    p = command("state", cmd_state, "print the computed state")
    p.add_argument("--at", metavar="EVENT", help="state as of this event id")
    p.add_argument("--canonical", action="store_true", help="canonical JSON on one line")
    team_option(p)

    sess = sub.add_parser("session", help="agent sessions").add_subparsers(
        title="session commands", metavar="COMMAND", required=True
    )
    for name, handler, text in (
        ("start", cmd_session_start, "start a session on a task (the agent's or the checkout's)"),
        ("end", cmd_session_end, "end the current session, or a session by id"),
    ):
        p = command(name, handler, text, sess)
        if name == "start":
            p.add_argument("--task", required=True)
            p.add_argument(
                "--trace-level", type=int, choices=(1, 2, 3),
                help="default: the level in force for the task's initiative, else the "
                "team's, else 2",
            )  # fmt: skip
            p.add_argument("--tool", default="claude-code")
        else:
            p.add_argument("--tool", help="tool of the session (default: the one that started it)")
            p.add_argument("--session", help="end this session (id or prefix), not the current one")
            summary = p.add_mutually_exclusive_group()
            summary.add_argument("--summary", help="summary: redacted, encrypted, kept in content")
            summary.add_argument("--summary-file", help="read the summary from this file")
        p.add_argument("--path", help="repository (default: current directory)")
        team_option(p)

    content = sub.add_parser("content", help="separable content").add_subparsers(
        title="content commands", metavar="COMMAND", required=True
    )
    p = command("status", cmd_content_status, "scope keys, blobs and wraps on this node", content)
    team_option(p)

    p = command("mcp", cmd_mcp, "MCP server over stdio for an agent tool")
    p.add_argument("--tool", required=True, help="agent tool, e.g. claude-code or other:<name>")
    p.add_argument("--path", help="repository (default: current directory)")
    team_option(p, select=False)

    p = command("hook", cmd_hook, "run an agent or git hook (called by the tools)")
    p.add_argument("tool", choices=("claude-code", "git"))
    p.add_argument("event")
    p.add_argument("args", nargs="*")

    hooks_parser = sub.add_parser("hooks", help="install agent and git hooks").add_subparsers(
        title="hooks commands", metavar="COMMAND", required=True
    )
    p = command("install", cmd_hooks_install, "install hooks in a linked repository", hooks_parser)
    p.add_argument("--tool", required=True, choices=("claude-code", "codex", "git"))
    p.add_argument("--path", default=".", help="repository (default: current directory)")
    p.add_argument("--enforce", action="store_true", help="git: reject commits without trailer")
    p.add_argument(
        "--project",
        help="pin the hooks and MCP server to this project (default: the repo.toml's)",
    )
    p.add_argument(
        "--command", default="agatha", help="command that runs agatha (default: agatha on PATH)"
    )

    p = command("metrics", cmd_metrics, "dogfood metrics per day, read-only (decision 0057)")
    p.add_argument("--from", dest="from_day", metavar="DATE", help="first day, YYYY-MM-DD")
    p.add_argument(
        "--to", dest="to_day", metavar="DATE", help="last day, YYYY-MM-DD (default: today)"
    )
    p.add_argument("--format", choices=("md", "json"), default="md")
    p.add_argument(
        "--utc-offset",
        metavar="+HH:MM",
        help="where days start, e.g. --utc-offset=-03:00 (default: this machine's now)",
    )
    p.add_argument(
        "--notes", metavar="FILE", help=f"notes file (default: {metrics.DEFAULT_NOTES} if present)"
    )
    team_option(p)

    help_text = (
        "a pilot's baseline: link the repository, import its history since a date, "
        "summarize its dependencies, report its changes and list candidate rules, written "
        "to DIR as baseline.md and baseline.pdf (decision 0138)"
    )
    p = command("baseline", cmd_baseline, help_text)
    p.add_argument("--repo", metavar="PATH", help="checkout of the repository (default: .)")
    p.add_argument(
        "--since", metavar="DATE",
        help="history from this date (YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ, UTC), as "
        "`ingest git --since` and `ingest ci --since`; the change report starts that day",
    )  # fmt: skip
    p.add_argument("--out", metavar="DIR", help="directory for baseline.md, .pdf and .json")
    p.add_argument(
        "--to", dest="to_day", metavar="DATE", help="last day of the change report (default: today)"
    )
    p.add_argument(
        "--utc-offset", default="+00:00", metavar="+HH:MM",
        help="where the report's days start (default: +00:00, as --since)",
    )  # fmt: skip
    p.add_argument("--slug", help="repo slug host/owner/name (default: from the origin remote)")
    p.add_argument("--commit", default="HEAD", help="commit to summarize (default: HEAD)")
    p.add_argument("--no-forge", action="store_true", help="local git only, no GitHub API")
    team_option(p)
    baseline_options(p)
    baseline_ = p.add_subparsers(title="baseline commands", metavar="COMMAND")
    p = command(
        "graph",
        cmd_baseline_graph,
        "summarize a repository's dependencies with agatha-scan index and graph, "
        "read-only (decision 0136)",
        baseline_,
    )
    p.add_argument("--repo", metavar="PATH", help="checkout of the repository (default: .)")
    p.add_argument("--commit", default="HEAD", help="commit to summarize (default: HEAD)")
    p.add_argument(
        "--out", metavar="FILE",
        help="write the JSON summary to FILE and its Markdown next to it, FILE with .md "
        "(default: .agatha/baseline/graph.json in the repository, read by agatha_repo_summary)",
    )  # fmt: skip
    baseline_options(p)
    p.add_argument("--json", action="store_true", help="print the JSON summary, not Markdown")

    report = sub.add_parser("report", help="reports computed from the log").add_subparsers(
        title="report commands", metavar="COMMAND", required=True
    )
    p = command(
        "changes",
        cmd_report_changes,
        "change-management report of the PRs merged in a period, read-only (decision 0125)",
        report,
    )
    p.add_argument("--from", dest="from_day", metavar="DATE", required=True, help="YYYY-MM-DD")
    p.add_argument("--to", dest="to_day", metavar="DATE", required=True, help="YYYY-MM-DD")
    p.add_argument(
        "--repo",
        action="append",
        metavar="R",
        help="only this repository, host/owner/name (repeatable; default: all)",
    )
    p.add_argument("--format", choices=("md", "json", "pdf"), default="md")
    p.add_argument(
        "--utc-offset",
        metavar="+HH:MM",
        help="where days start, e.g. --utc-offset=-03:00 (default: this machine's now)",
    )
    p.add_argument("--output", "-o", metavar="FILE", help="write to FILE (default: stdout)")
    team_option(p)

    p = command("verify", cmd_verify, "rebuild state from the log and compare with the store")
    p.add_argument(
        "--repair",
        action="store_true",
        help="check invalid events again, then rewrite the projection if it differs",
    )
    team_option(p)

    p = command("hosted", cmd_hosted, "turn hosted mode on or off: many persons, passkey login")
    p.add_argument("--origin", help="the origin people sign in at, e.g. https://app.example.com")
    p.add_argument("--off", action="store_true", help="turn hosted mode off")

    p = command("serve", cmd_serve, "HTTP API and web app on localhost, periodic sync")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--sync-interval", type=float, default=60.0, help="seconds between syncs")
    p.add_argument(
        "--ingest-interval",
        type=float,
        default=300.0,
        help="seconds between `ingest git` + `ingest ci` of linked repos and Shortcut "
        "polls (0: never)",
    )
    p.add_argument(
        "--web-dir", help="built web app (default: $AGATHA_WEB_DIR or this checkout's web/dist)"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler: Handler | None = getattr(args, "func", None)
    if handler is None:
        parser.print_help()
        return OK
    home = Home(args.home) if args.home else Home()
    try:
        if getattr(args, "select_project", False) and home.exists():
            here = getattr(args, "path", None) or "."
            args.team = projects.pick_here(home.load(), args.team, os.environ, here)
        return handler(home, args)
    except (ConfigError, organizations.OrganizationError) as exc:
        err(str(exc))
        return USAGE
    except SyncError as exc:
        err(f"sync failed: {exc}")
        return FAILED
    except IngestError as exc:
        err(f"ingestion failed: {exc}")
        return FAILED
