"""The CLI makes drafts and prints their short ids and URLs; the page signs them."""

import re
from pathlib import Path

import pytest
from agatha_core.validate import Status
from agatha_node import phrase
from agatha_node.api import create_app
from agatha_node.cli import main
from agatha_node.config import Home
from agatha_node.team import TeamNode
from fastapi.testclient import TestClient
from nodekit import Page, Person, bare_remote

TEAM = "tm_acme"
PORT = "1"  # nothing listens there: the CLI warns that serve is not running


class Cli:
    def __init__(self, home: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.home = home
        self.capsys = capsys

    def __call__(self, *argv: str) -> tuple[int, str, str]:
        code = main(["--home", str(self.home), *argv])
        captured = self.capsys.readouterr()
        return code, captured.out, captured.err

    def draft(self, *argv: str) -> tuple[str, str]:
        """Run a draft command; return the short id and the one-use code it printed."""
        code, stdout, stderr = self(*argv, "--port", PORT)
        assert code == 0, stderr
        short = re.search(r"^draft ([0-9a-f]{8})", stdout, re.M)
        url = re.search(r"http://localhost:1/(sign|register)#s=([A-Za-z0-9_-]+)", stdout)
        assert short is not None and url is not None, stdout
        assert "agatha serve is not running" in stderr
        return short.group(1), url.group(2)


@pytest.fixture
def setup(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> tuple[Cli, Home, TestClient, Page, Person]:
    """A team created through the CLI and the page, with the founder's drafts signed."""
    cli = Cli(tmp_path / "h", capsys)
    cli("init", "--node", "n_luis_mac")
    remote = bare_remote(tmp_path / "log.git")
    code, stdout, _ = cli(
        "team", "create", "--name", "Acme", "--log-remote", remote, "--person", "p_luis",
        "--port", PORT, "--origin", "http://localhost:7340",
    )  # fmt: skip
    assert code == 0
    url = re.search(r"/register#s=([A-Za-z0-9_-]+)", stdout)
    assert url is not None
    home = Home(tmp_path / "h")
    client = TestClient(create_app(home))
    page = Page(client, url.group(1))
    luis = Person("p_luis")
    assert page.register(luis, TEAM).status_code == 200
    [creation] = page.drafts()
    assert page.sign(luis, creation["id"]).status_code == 201
    for draft in page.drafts():
        assert page.sign(luis, draft["id"]).status_code == 201
    return cli, home, client, page, luis


def shown(page: Page, short: str) -> dict[str, object]:
    [draft] = [d for d in page.drafts() if d["short"] == short]
    return draft


def test_initiative_task_and_role_drafts(
    setup: tuple[Cli, Home, TestClient, Page, Person],
) -> None:
    cli, home, client, _, luis = setup
    short, code = cli.draft(
        "initiative", "create", "--title", "Phase 4", "--repo", "github.com/agathaos-dev/agathaos"
    )
    page = Page(client, code)
    initiative = shown(page, short)
    assert initiative["type"] == "initiative.created"
    assert initiative["data"] == {
        "title": "Phase 4",
        "repos": ["github.com/agathaos-dev/agathaos"],
        "priority": 1,
    }
    # A task on the unsigned initiative chains after it.
    task_short, _ = cli.draft("task", "create", "--initiative", short, "--title", "Inbox")
    task = shown(page, task_short)
    assert task["blocked_by"] == [short]
    assert page.sign(luis, str(task["id"])).status_code == 409
    assert page.sign(luis, str(initiative["id"])).status_code == 201
    assert page.sign(luis, str(task["id"])).status_code == 201
    grant_short, _ = cli.draft("role", "grant", "--role", "observer", "--scope", short[:6])
    grant = shown(page, grant_short)
    assert grant["data"] == {"person": "p_luis", "role": "observer", "scope": initiative["id"]}
    assert grant["context"] == {"initiative_title": "Phase 4"}
    assert page.sign(luis, str(grant["id"])).status_code == 201

    state = client.get(f"/api/t/{TEAM}/state").json()
    assert state["initiatives"][initiative["id"]]["title"] == "Phase 4"
    assert state["tasks_by_state"] == {"open": [task["id"]]}
    assert state["invalid_by_authority"] == []

    code_, stdout, _ = cli("sign", "--port", PORT)
    assert code_ == 0 and "nothing to sign. Agatha is still watching." in stdout
    code_, _, stderr = cli("task", "create", "--initiative", "zz", "--title", "x", "--port", PORT)
    assert code_ == 2 and "not an event id" in stderr
    code_, _, stderr = cli("task", "create", "--initiative", "0000", "--title", "x", "--port", PORT)
    assert code_ == 2 and "no initiative 0000" in stderr


def test_decisions_and_task_proposals_from_agents(
    setup: tuple[Cli, Home, TestClient, Page, Person],
) -> None:
    cli, home, client, page, luis = setup
    _, code = cli.draft("initiative", "create", "--title", "Phase 4")
    page = Page(client, code)
    [initiative] = page.drafts()
    assert page.sign(luis, initiative["id"]).status_code == 201
    with TeamNode(home, TEAM) as node:
        agent = node.emitter.agent_actor("claude-code")
        proposed, result = node.emitter.emit(
            "decision.proposed",
            agent,
            {
                "subject": "Where drafts live",
                "alternatives": [{"id": "a", "title": "Files"}, {"id": "b", "title": "SQLite"}],
                "recommended": "a",
                "scope": "team",
                "anchors": [],
            },
        )
        assert result.status is Status.VALID
        task_proposal, result = node.emitter.emit(
            "task.proposed", agent, {"initiative": initiative["id"], "title": "Write the runbook"}
        )
        assert result.status is Status.VALID

    short, _ = cli.draft("decision", "sign", proposed["id"][7:15], "--choice", "a")
    signed = shown(page, short)
    assert signed["context"]["subject"] == "Where drafts live"  # type: ignore[index]
    assert page.sign(luis, str(signed["id"])).status_code == 201
    code_, _, stderr = cli("decision", "reject", proposed["id"], "--port", PORT)
    assert code_ == 2 and "is signed, not proposed" in stderr

    short, _ = cli.draft("task", "create", "--from-proposal", task_proposal["id"][7:13])
    task = shown(page, short)
    assert task["data"] == {
        "initiative": initiative["id"],
        "title": "Write the runbook",
        "proposal": task_proposal["id"],
    }
    assert page.sign(luis, str(task["id"])).status_code == 201

    with TeamNode(home, TEAM) as node:
        doc = node.refresh().doc
    assert doc["decisions"][proposed["id"]]["state"] == "signed"
    assert doc["decisions"][proposed["id"]]["choice"] == "a"
    assert doc["tasks"][task["id"]]["title"] == "Write the runbook"
    assert doc["invalid_by_authority"] == []


def test_sign_lists_waiting_drafts(
    setup: tuple[Cli, Home, TestClient, Page, Person],
) -> None:
    cli, _, _, _, _ = setup
    short, _ = cli.draft("role", "grant", "--role", "observer")
    code, stdout, _ = cli("sign", "--port", PORT)
    assert code == 0 and f"draft {short}  role.granted  observer to p_luis (team)" in stdout
    assert "http://localhost:1/sign#s=" in stdout


def test_the_cli_and_the_api_show_the_same_words_for_a_draft(
    setup: tuple[Cli, Home, TestClient, Page, Person],
) -> None:
    """P15.23: people compare the words, not the hex; the node computes both."""
    cli, _, client, _, _ = setup
    code, stdout, _ = cli("role", "grant", "--role", "observer", "--port", PORT)
    assert code == 0
    found = re.search(r"^draft ([0-9a-f]{8})  .*\n  words: ([a-z]+(?: [a-z]+){3})$", stdout, re.M)
    assert found is not None, stdout
    short, words = found.groups()
    url = re.search(r"/sign#s=([A-Za-z0-9_-]+)", stdout)
    assert url is not None
    draft = shown(Page(client, url.group(1)), short)
    assert draft["phrase"] == words == phrase.of_id(str(draft["id"]))
    assert "check that the page shows the same words before you sign" in stdout
    code, stdout, _ = cli("sign", "--port", PORT)
    assert code == 0 and f"  words: {words}\n" in stdout


def test_key_revoke_drafts_key_revoked_as_settings_would(
    setup: tuple[Cli, Home, TestClient, Page, Person],
) -> None:
    cli, home, client, _, luis = setup
    with TeamNode(home, TEAM) as node:
        keys = node.refresh().doc["keys"]
    [node_key] = [k for k, v in keys.items() if v["key_class"] == "node"]
    short, code = cli.draft("key", "revoke", "--key", node_key, "--project", TEAM)
    page = Page(client, code)
    draft = shown(page, short)
    assert draft["type"] == "key.revoked" and draft["data"] == {"key": node_key}
    code_, _, stderr = cli("key", "revoke", "--key", node_key, "--port", PORT)
    assert code_ == 2 and f"draft {short} is the same" in stderr
    assert page.sign(luis, str(draft["id"])).status_code == 201
    with TeamNode(home, TEAM) as node:
        doc = node.refresh().doc
    assert "revoked_by" in doc["keys"][node_key] and doc["invalid_by_authority"] == []
    code_, _, stderr = cli("key", "revoke", "--key", node_key, "--port", PORT)
    assert code_ == 2 and "is revoked already" in stderr
    code_, _, stderr = cli("key", "revoke", "--key", "k_nobody", "--port", PORT)
    assert code_ == 2 and "no key k_nobody in this team" in stderr


def test_signal_handle_drafts_signal_handled_for_the_sign_page(
    setup: tuple[Cli, Home, TestClient, Page, Person],
) -> None:
    cli, home, client, _, luis = setup
    with TeamNode(home, TEAM) as node:
        agent = node.emitter.agent_actor("claude-code")
        data = {"severity": 2, "reason": "Two agents share one marker", "anchors": []}
        raised, result = node.emitter.emit("signal.raised", agent, data)
        assert result.status is Status.VALID

    action = "Fixed by per-agent session state (decision 0052)"
    short, code = cli.draft("signal", "handle", raised["id"][7:15], "--action", action)
    _, stdout, _ = cli("sign", "--port", PORT)
    assert f"draft {short}  signal.handled  {raised['id'][7:15]}" in stdout
    page = Page(client, code)
    draft = shown(page, short)
    assert draft["data"] == {"signal": raised["id"], "action": action}
    code_, _, stderr = cli("signal", "handle", raised["id"], "--action", action, "--port", PORT)
    assert code_ == 2 and f"draft {short} already acts on this item" in stderr

    assert page.sign(luis, str(draft["id"])).status_code == 201
    with TeamNode(home, TEAM) as node:
        doc = node.refresh().doc
    assert doc["signals"][raised["id"]]["state"] == "handled"
    assert doc["signals"][raised["id"]]["action"] == action
    assert doc["invalid_by_authority"] == []
    code_, _, stderr = cli("signal", "handle", raised["id"], "--action", "again", "--port", PORT)
    assert code_ == 2 and "is handled, not raised" in stderr


def test_decision_supersede_with_a_new_or_an_existing_proposal(
    setup: tuple[Cli, Home, TestClient, Page, Person],
) -> None:
    cli, home, client, page, luis = setup
    alternatives = [{"id": "a", "title": "Files"}, {"id": "b", "title": "SQLite"}]
    with TeamNode(home, TEAM) as node:
        agent = node.emitter.agent_actor("claude-code")
        first, result = node.emitter.emit(
            "decision.proposed",
            agent,
            {
                "subject": "Where drafts live",
                "alternatives": alternatives,
                "recommended": "a",
                "scope": "team",
                "anchors": [{"kind": "repo", "repo": "github.com/acme/api"}],
            },
        )
        assert result.status is Status.VALID
    code_, _, stderr = cli(
        "decision", "supersede", first["id"], "--by", first["id"], "--port", PORT
    )
    assert code_ == 2 and "cannot supersede" in stderr and "proposed" in stderr
    short, _ = cli.draft("decision", "sign", first["id"][7:15], "--choice", "a")
    assert page.sign(luis, str(shown(page, short)["id"])).status_code == 201

    # A new proposal by the person, then the supersession that names it.
    code, stdout, stderr = cli(
        "decision", "supersede", first["id"][7:15], "--subject", "Where drafts live, shared",
        "--alternative", "Files", "--alternative", "SQLite", "--recommended", "1", "--port", PORT,
    )  # fmt: skip
    assert code == 0, stderr
    proposed, superseding = re.findall(r"^draft ([0-9a-f]{8})", stdout, re.M)
    assert f"draft {proposed}  decision.proposed  Where drafts live, shared" in stdout
    assert f"draft {superseding}  decision.superseded  {first['id'][7:15]} by {proposed}" in stdout
    new = shown(page, proposed)
    assert new["data"] == {
        "subject": "Where drafts live, shared",
        "alternatives": ["Files", "SQLite"],
        "recommended": 1,
        "scope": "team",
        "anchors": [{"kind": "repo", "repo": "github.com/acme/api"}],
    }
    assert shown(page, superseding)["data"] == {"original": first["id"], "by": new["id"]}
    code_, _, stderr = cli("decision", "supersede", first["id"], "--by", proposed, "--port", PORT)
    assert code_ == 2 and f"draft {superseding} already acts on this item" in stderr
    for draft in (proposed, superseding):
        assert page.sign(luis, str(shown(page, draft)["id"])).status_code == 201
    short, _ = cli.draft("decision", "sign", str(new["id"])[7:15], "--choice", "1")
    assert page.sign(luis, str(shown(page, short)["id"])).status_code == 201

    # An agent proposes the third; the person supersedes the second with it.
    with TeamNode(home, TEAM) as node:
        third, result = node.emitter.emit(
            "decision.proposed",
            agent,
            {
                "subject": "Where drafts live, hosted",
                "alternatives": alternatives,
                "recommended": "a",
                "scope": "team",
                "anchors": [],
            },
        )
        assert result.status is Status.VALID
    code_, _, stderr = cli(
        "decision", "supersede", first["id"], "--by", third["id"], "--port", PORT
    )
    assert code_ == 2 and "is superseded" in stderr
    code_, _, stderr = cli("decision", "supersede", str(new["id"]), "--port", PORT)
    assert code_ == 2 and "--by" in stderr and "--subject" in stderr
    short, _ = cli.draft("decision", "supersede", str(new["id"]), "--by", third["id"][7:15])
    assert shown(page, short)["data"] == {"original": new["id"], "by": third["id"]}
    assert page.sign(luis, str(shown(page, short)["id"])).status_code == 201
    short, _ = cli.draft("decision", "sign", third["id"], "--choice", "a")
    assert page.sign(luis, str(shown(page, short)["id"])).status_code == 201

    with TeamNode(home, TEAM) as node:
        doc = node.refresh().doc
    states = [doc["decisions"][d]["state"] for d in (first["id"], new["id"], third["id"])]
    assert states == ["superseded", "superseded", "signed"]
    assert doc["decisions"][third["id"]]["replaces"] == [new["id"]]
    assert doc["invalid_by_authority"] == []


def two_tasks(cli: Cli, home: Home, page: Page, luis: Person) -> list[str]:
    """An initiative with tasks First and Second, drafted by the CLI and signed."""
    short, _ = cli.draft("initiative", "create", "--title", "Phase 6", "--repo", "github.com/a/b")
    assert page.sign(luis, str(shown(page, short)["id"])).status_code == 201
    for title in ("First", "Second"):
        task, _ = cli.draft("task", "create", "--initiative", short, "--title", title)
        assert page.sign(luis, str(shown(page, task)["id"])).status_code == 201
    with TeamNode(home, TEAM) as node:
        doc = node.refresh().doc
    (initiative,) = doc["initiatives"].values()
    return list(initiative["tasks"])


def test_queue_commands_propose_show_verify_confirm_and_dismiss(
    setup: tuple[Cli, Home, TestClient, Page, Person],
) -> None:
    cli, home, _, page, luis = setup
    first, second = two_tasks(cli, home, page, luis)
    code, stdout, _ = cli("queue", "propose")
    assert code == 0 and stdout.startswith("proposed sha256:")
    proposal = stdout.split()[1]
    code, stdout, _ = cli("queue", "propose")
    assert "nothing to propose" in stdout
    code, stdout, _ = cli("queue", "show")
    assert "p_luis: computed order (queue/1)" in stdout
    assert f"1. {first[7:15]} First (open)" in stdout and f"2. {second[7:15]} Second" in stdout
    assert f"proposal {proposal[7:15]} (proposed)" in stdout and "no confirmed queue" in stdout
    code, stdout, _ = cli("queue", "verify", proposal[7:15])
    assert code == 0 and stdout.startswith("reproduced: the history of")

    with TeamNode(home, TEAM) as node:  # a node that ordered otherwise
        basis = {"algorithm": "queue/1", "events": node.store.heads()}
        wrong, _ = node.emitter.emit(
            "queue.proposed",
            node.emitter.system_actor("agatha"),
            {"person": "p_luis", "tasks": [second, first], "basis": basis},
        )
    code, stdout, _ = cli("queue", "verify", wrong["id"])
    assert code == 1 and stdout.startswith("not reproduced")

    short, _ = cli.draft(
        "queue", "confirm", wrong["id"][7:15], "--order", f"{first[7:15]},{second}"
    )
    assert shown(page, short)["data"] == {"proposal": wrong["id"], "tasks": [first, second]}
    code, _, stderr = cli("queue", "dismiss", proposal, "--port", PORT)
    assert code == 2 and f"draft {short} already acts on this item" in stderr  # one per queue
    code, _, stderr = cli("queue", "confirm", first, "--port", PORT)
    assert code == 2 and "no queue proposal" in stderr
    code, _, stderr = cli("queue", "confirm", proposal, "--order", first, "--port", PORT)
    assert code == 2 and "each once" in stderr


def test_dependency_confirm_and_dismiss_draft_lists_by_ids_initiative_or_all(
    setup: tuple[Cli, Home, TestClient, Page, Person], monkeypatch: pytest.MonkeyPatch
) -> None:
    from agatha_node import inbox

    monkeypatch.setattr(inbox, "LIST_MAX", 2)  # 256 in a list; 2 here, to see the chunks
    cli, home, _, page, luis = setup
    first, second = two_tasks(cli, home, page, luis)
    short, _ = cli.draft("initiative", "create", "--title", "Phase 7", "--repo", "github.com/a/c")
    assert page.sign(luis, str(shown(page, short)["id"])).status_code == 201
    for title in ("Third", "Fourth"):
        made, _ = cli.draft("task", "create", "--initiative", short, "--title", title)
        assert page.sign(luis, str(shown(page, made)["id"])).status_code == 201
    with TeamNode(home, TEAM) as node:
        doc = node.refresh().doc
        later = next(i for i, v in doc["initiatives"].items() if v["title"] == "Phase 7")
        third, fourth = doc["initiatives"][later]["tasks"]

        def depends(source: str, target: str, tool: str = "claude-code") -> str:
            data = {"from": source, "to": target, "origin": "declared", "anchors": []}
            event, _ = node.emitter.emit(
                "dependency.proposed", node.emitter.agent_actor(tool), data
            )
            return str(event["id"])

        d1, d2 = depends(second, first), depends(first, second)
        d3, d4, d5 = depends(fourth, third), depends(third, fourth), depends(fourth, first)
        d6 = depends(third, first, "other:codex")

    def drafted(stdout: str) -> list[object]:
        return [shown(page, s)["data"] for s in re.findall(r"^draft ([0-9a-f]{8})", stdout, re.M)]

    code, _, stderr = cli("dependency", "confirm", "--port", PORT)
    assert code == 2 and "name dependency proposals, or pass --initiative or --all" in stderr
    code, stdout, _ = cli("dependency", "confirm", d2[7:15], d1[7:15], "--port", PORT)
    assert code == 0 and "2 dependencies in 1 draft" in stdout
    [listed] = drafted(stdout)
    assert listed == {"proposals": sorted([d1, d2])}
    assert page.sign(luis, str(page.drafts()[0]["id"])).status_code == 201

    # Phase 7's open proposals of claude-code: three, in lists of at most two.
    code, stdout, _ = cli(
        "dependency", "confirm", "--initiative", later[7:15], "--proposed-by", "claude-code",
        "--port", PORT,
    )  # fmt: skip
    assert code == 0 and "3 dependencies in 2 drafts, one passkey prompt" in stdout
    ordered = sorted([d3, d4, d5])
    assert drafted(stdout) == [{"proposals": ordered[:2]}, {"proposal": ordered[2]}]
    code, _, stderr = cli("dependency", "dismiss", "--all", "--port", PORT)
    assert code == 2 and "already acts on this item" in stderr
    for draft in page.drafts():
        assert page.sign(luis, str(draft["id"])).status_code == 201

    code, stdout, _ = cli("dependency", "dismiss", "--all", "--port", PORT)
    assert code == 0 and "1 dependency in 1 draft" in stdout
    assert drafted(stdout) == [{"proposal": d6}]
    assert page.sign(luis, str(page.drafts()[0]["id"])).status_code == 201
    code, _, stderr = cli("dependency", "confirm", "--all", "--port", PORT)
    assert code == 2 and "no open dependency proposal" in stderr
    with TeamNode(home, TEAM) as node:
        states = {d: v["state"] for d, v in node.refresh().doc["dependencies"].items()}
    assert states == {d: "confirmed" for d in (d1, d2, d3, d4, d5)} | {d6: "dismissed"}


def test_dependency_commands_confirm_dismiss_withdraw_and_overlaps(
    setup: tuple[Cli, Home, TestClient, Page, Person],
) -> None:
    cli, home, _, page, luis = setup
    first, second = two_tasks(cli, home, page, luis)
    with TeamNode(home, TEAM) as node:
        agent = node.emitter.agent_actor("claude-code")
        data = {"from": second, "to": first, "origin": "declared", "anchors": []}
        proposed, _ = node.emitter.emit("dependency.proposed", agent, data)

    code, _, stderr = cli("dependency", "withdraw", proposed["id"], "--port", PORT)
    assert code == 2 and "cannot sign dependency.withdrawn" in stderr  # not confirmed yet
    short, _ = cli.draft("dependency", "dismiss", proposed["id"][7:15])
    draft = shown(page, short)
    assert draft["data"] == {"proposal": proposed["id"]}
    assert draft["context"] == {
        "proposal_kind": "dependency",
        "dependency": {"from": second, "to": first, "origin": "declared", "state": "proposed",
                       "from_title": "Second", "to_title": "First"},
    }  # fmt: skip
    assert page.sign(luis, str(draft["id"])).status_code == 201
    short, _ = cli.draft("dependency", "confirm", proposed["id"][7:15])
    assert page.sign(luis, str(shown(page, short)["id"])).status_code == 201
    short, _ = cli.draft("dependency", "withdraw", proposed["id"][7:15])
    assert shown(page, short)["data"] == {"dependency": proposed["id"]}
    code, stdout, _ = cli("dependency", "overlaps")
    assert code == 0 and "no new overlap" in stdout
