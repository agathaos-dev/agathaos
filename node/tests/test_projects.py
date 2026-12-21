"""Multi-project node (phase 11; docs/specs/08-organizations-and-projects.md, "Project
selection on a node", "Node identity across organizations" and "Migration").

One node holds projects of several organizations. Every command, the MCP server and
every hook resolve the project in the same order; each organization has its own node
and encryption keys; and a team log that gains an organization keeps its keys.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
import pytest
from agatha_core.store import SQLiteEventStore
from agatha_core.validate import Status
from agatha_node import hooks, projects
from agatha_node.api import create_app
from agatha_node.cli import main
from agatha_node.config import Config, ConfigError, Home, TeamConfig, key_id_for
from agatha_node.gateway import Gateway, find_repo
from agatha_node.mcp_server import build_server
from agatha_node.repos import RepoLink, read_link
from agatha_node.team import TeamNode, join
from agatha_node.verify import verify
from fastapi.testclient import TestClient
from mcp import Client
from nodekit import Team, bare_remote, git, seed_log

NODE = "n_ana_mac"


# -- resolution order ---------------------------------------------------------------


def config_of(*teams: tuple[str, str | None]) -> Config:
    return Config(
        node=NODE,
        key=key_id_for(NODE),
        api_token="t",
        teams={t: TeamConfig("remote", "p_ana", organization=o) for t, o in teams},
    )


TWO = config_of(("tm_acme_api", "org_acme"), ("tm_globex_web", "org_globex"))
ACME_LINK = (RepoLink("tm_acme_api", "github.com/acme/api", organization="org_acme"), Path("r"))


def test_the_command_line_wins_over_the_environment_and_the_repository() -> None:
    env = {projects.PROJECT_ENV: "tm_globex_web"}
    assert projects.select(TWO, "tm_acme_api", env, None)[0] == "tm_acme_api"
    link = (RepoLink("tm_globex_web", "github.com/globex/web"), Path("r"))
    assert projects.select(TWO, "tm_acme_api", {}, link)[0] == "tm_acme_api"


def test_the_environment_wins_over_the_repository() -> None:
    env = {projects.PROJECT_ENV: "tm_globex_web"}
    assert projects.select(TWO, None, env, ACME_LINK)[0] == "tm_globex_web"


def test_the_repository_wins_over_the_only_project() -> None:
    one = config_of(("tm_acme_api", "org_acme"), ("tm_other", None))
    assert projects.select(one, None, {}, ACME_LINK)[0] == "tm_acme_api"
    alone = config_of(("tm_globex_web", "org_globex"))
    with pytest.raises(ConfigError, match="tm_acme_api, which is not on this node"):
        projects.select(alone, None, {}, ACME_LINK)  # never the only project instead


def test_the_only_project_when_nothing_names_one() -> None:
    alone = config_of(("tm_globex_web", "org_globex"))
    assert projects.select(alone, None, {}, None)[0] == "tm_globex_web"


def test_ambiguous_is_refused_listing_the_projects() -> None:
    with pytest.raises(ConfigError, match="tm_acme_api, tm_globex_web") as refused:
        projects.select(TWO, None, {}, None)
    assert "--project" in str(refused.value)
    assert projects.PROJECT_ENV in str(refused.value)


def test_a_project_named_but_not_on_the_node_is_refused() -> None:
    with pytest.raises(ConfigError, match="tm_nope is not on this node"):
        projects.select(TWO, None, {projects.PROJECT_ENV: "tm_nope"}, None)


def test_a_repository_of_another_organization_is_refused() -> None:
    link = (RepoLink("tm_acme_api", "github.com/acme/api", organization="org_globex"), Path("r"))
    with pytest.raises(ConfigError, match="of org_globex"):
        projects.select(TWO, None, {}, link)


def test_config_keeps_projects_by_organization(tmp_path: Path) -> None:
    home = Home(tmp_path / "home")
    config = home.init(NODE)
    config.teams = dict(TWO.teams) | {"tm_old": TeamConfig("remote", "p_ana")}
    home.save(config)
    text = home.config_path.read_text()
    assert "[orgs.org_acme.teams.tm_acme_api]" in text
    assert "[teams.tm_old]" in text
    loaded = home.load()
    assert loaded.organizations() == {"org_acme": ["tm_acme_api"], "org_globex": ["tm_globex_web"]}
    assert loaded.teams["tm_old"].organization is None


# -- use case 1: one node, two organizations, two repositories, two tools ---------------


@dataclass
class Org:
    org: str
    team: Team
    person: str
    slug: str
    tool: str
    remote: str = ""
    task: str = ""
    repo: Path = Path()


def two_organizations(tmp_path: Path) -> tuple[Home, dict[str, Org]]:
    """Ana's node: `p_ana` in org_acme (repo acme/api, Claude Code) and `p_ana2` in
    org_globex (repo globex/web, Codex), each project with this node's keys of its
    organization registered, and each repository linked."""
    home = Home(tmp_path / "ana")
    home.init(NODE)
    orgs = {
        "acme": Org("org_acme", Team("tm_acme_api", "p_ana"), "p_ana", "acme/api", "claude-code"),
        "globex": Org(
            "org_globex", Team("tm_globex_web", "p_ana2"), "p_ana2", "globex/web", "codex"
        ),
    }
    for name, org in orgs.items():
        seed = SQLiteEventStore(":memory:")
        org.team.create(seed)
        initiative = org.team.initiative(seed, [f"github.com/{org.slug}"])
        org.task = org.team.task(seed, initiative, f"{name} task")
        org.remote = bare_remote(tmp_path / f"{name}-log.git")
        (tmp_path / f"{name}-seed").mkdir()
        seed_log(org.remote, seed.valid_events(), tmp_path / f"{name}-seed")
        joined, _ = join(home, org.remote, org.person, org.org)
        assert joined == org.team.team
        with TeamNode(home, joined) as node:
            org.team.register_node(node.store, node.key_draft())
            org.team.register_node(node.store, node.encryption_key_draft())
            node.sync()
        org.repo = tmp_path / name / org.slug.split("/")[1]
        org.repo.mkdir(parents=True)
        git(org.repo, "init", "-q", "--initial-branch=main")
        git(org.repo, "remote", "add", "origin", f"git@github.com:{org.slug}.git")
        (org.repo / "README.md").write_text(f"{name}\n")
        git(org.repo, "add", ".")
        git(org.repo, "commit", "-q", "-m", "init")
        argv = ["--home", str(home.root), "repo", "link", "--path", str(org.repo)]
        assert main([*argv, "--project", org.team.team]) == 0
        git(org.repo, "add", ".agatha/repo.toml")
        git(org.repo, "commit", "-q", "-m", "link")
    return home, orgs


def call(server: Any, name: str, args: dict[str, Any] | None = None) -> tuple[bool, Any]:
    async def run() -> tuple[bool, Any]:
        async with Client(server) as client:
            result = await client.call_tool(name, args or {})
            return result.is_error, result.structured_content or result.content

    return anyio.run(run)


def registered(node: TeamNode) -> dict[str, str]:
    """Public keys of the node and encryption keys registered in a project's log."""
    return {
        e["data"]["key"]: e["data"]["public_key"]
        for e in node.store.valid_events()
        if e["type"] == "key.registered" and e["data"]["key_class"] in ("node", "encryption")
    }


def test_two_organizations_never_see_the_same_public_key(tmp_path: Path) -> None:
    home, orgs = two_organizations(tmp_path)
    config = home.load()
    node_keys, encryption_keys = set(), set()
    for org in orgs.values():
        with TeamNode(home, org.team.team) as node:
            keys = registered(node)
            assert node.node_key_registered() and node.encryption_key_registered()
        node_keys.add(keys[config.key])
        encryption_keys.add(keys[config.key + "_x25519"])
        assert keys[config.key] == home.public_key(config, org.org)
        assert (home.root / "keys" / org.org / f"{NODE}.ed25519").exists()
    assert len(node_keys) == 2 and len(encryption_keys) == 2
    assert home.public_key(config) not in node_keys  # the node's own key is neither


def test_use_case_1_each_project_stays_in_its_organization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, orgs = two_organizations(tmp_path)
    app = create_app(home)
    started: dict[str, str] = {}
    for name, org in orgs.items():
        other = orgs["globex" if name == "acme" else "acme"]
        # The MCP server is launched in the repository with no --project: its
        # gateway resolves the project from the repository's repo.toml.
        repo = find_repo(org.repo)
        assert repo is not None and repo.link.organization == org.org

        def gateway(repo: Any = repo) -> Gateway:
            return Gateway(home, None, repo, http=TestClient(app), environ={})

        server = build_server(gateway, org.tool)
        failed, status = call(server, "agatha_status")
        assert not failed
        assert org.task in json.dumps(status) and other.task not in json.dumps(status)
        failed, _ = call(server, "agatha_task_context", {"task": other.task})
        assert failed  # the other organization's task is unknown here
        failed, answer = call(server, "agatha_start_session", {"task": org.task})
        assert not failed, answer
        started[name] = answer["session"]

        # The commit made in the repository carries this project's session.
        monkeypatch.chdir(org.repo)
        (org.repo / "work.txt").write_text(name)
        message = org.repo / "MSG"
        message.write_text("work\n")
        hooks.prepare_commit_msg(message, {})
        assert f"Agatha-Session: {started[name]}" in message.read_text()

    for name, org in orgs.items():
        other = orgs["globex" if name == "acme" else "acme"]
        with TeamNode(home, org.team.team) as node:
            node.sync()
            doc = node.state().doc
            assert started[name] in doc["sessions"]
            assert doc["sessions"][started[name]]["actor"]["tool"] == org.tool
            log = "".join(
                path.read_text() for path in (home.log_dir(org.team.team) / "events").rglob("*")
                if path.is_file()
            )  # fmt: skip
        with TeamNode(home, other.team.team) as theirs:
            their_keys = list(registered(theirs).values())
        assert log and started[name] in log
        names = (other.org, other.team.team, other.person, *their_keys)
        for mention in [json.dumps(n) for n in names] + [other.slug]:
            assert mention not in log, mention


def test_a_worktree_resolves_its_main_checkouts_project(tmp_path: Path) -> None:
    home, orgs = two_organizations(tmp_path)
    acme = orgs["acme"]
    worktree = tmp_path / "acme-wt"
    git(acme.repo, "worktree", "add", "-q", "-b", "feature", str(worktree))
    (worktree / ".agatha" / "repo.toml").unlink()  # only the main checkout's counts
    config = home.load()
    assert projects.select_here(config, None, {}, worktree)[0] == "tm_acme_api"
    env = {projects.PROJECT_ENV: "tm_globex_web"}
    assert projects.select_here(config, None, env, worktree)[0] == "tm_globex_web"


def test_commands_resolve_the_project_from_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home, orgs = two_organizations(tmp_path)
    capsys.readouterr()
    for org in orgs.values():
        monkeypatch.chdir(org.repo)
        assert main(["--home", str(home.root), "state"]) == 0
        listed = capsys.readouterr().out
        other = orgs["globex" if org is orgs["acme"] else "acme"]
        assert org.task in listed and other.task not in listed
    monkeypatch.chdir(tmp_path)
    assert main(["--home", str(home.root), "state"]) == 2
    assert "tm_acme_api, tm_globex_web" in capsys.readouterr().err
    assert main(["--home", str(home.root), "state", "--project", "tm_acme_api"]) == 0
    monkeypatch.setenv(projects.PROJECT_ENV, "tm_globex_web")
    assert main(["--home", str(home.root), "state"]) == 0
    assert orgs["globex"].task in capsys.readouterr().out


def test_a_repository_belongs_to_one_project_of_an_organization(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home, orgs = two_organizations(tmp_path)
    acme, globex = orgs["acme"], orgs["globex"]
    # A second project of org_acme on this node.
    seed = SQLiteEventStore(":memory:")
    second = Team("tm_acme_web", "p_ana")
    second.create(seed)
    remote = bare_remote(tmp_path / "acme-web-log.git")
    (tmp_path / "acme-web-seed").mkdir()
    seed_log(remote, seed.valid_events(), tmp_path / "acme-web-seed")
    join(home, remote, "p_ana", "org_acme")
    link = ["--home", str(home.root), "repo", "link", "--path", str(acme.repo)]
    assert main([*link, "--project", "tm_acme_web"]) == 2
    assert "a repository belongs to one" in capsys.readouterr().err
    # Linked in another organization: allowed; repo.toml keeps its project.
    assert main([*link, "--project", globex.team.team]) == 0
    assert read_link(acme.repo).team == "tm_acme_api"
    assert str(acme.repo) in home.load().teams[globex.team.team].repos


def test_api_lists_an_organizations_projects_only(tmp_path: Path) -> None:
    home, orgs = two_organizations(tmp_path)
    client = TestClient(create_app(home))
    info = client.get("/api").json()
    assert info["organizations"] == {"org_acme": ["tm_acme_api"], "org_globex": ["tm_globex_web"]}
    acme = client.get("/api/o/org_acme").json()
    assert list(acme["projects"]) == ["tm_acme_api"]
    assert acme["projects"]["tm_acme_api"]["person"] == "p_ana"
    assert "tm_globex_web" not in json.dumps(acme)
    assert orgs["acme"].task in json.dumps(acme)
    assert client.get("/api/o/org_nope").status_code == 404


def test_api_says_which_logs_are_organizations(tmp_path: Path) -> None:
    """The web lists projects only: the node names each log's kind, so an organization
    log on the node (here org_acme's) is never offered as a project."""
    home, _ = two_organizations(tmp_path)
    config = home.load()
    config.teams["org_acme"] = TeamConfig("remote", "p_ana", organization="org_acme")
    home.save(config)
    info = TestClient(create_app(home)).get("/api").json()
    assert info["teams"] == ["org_acme", "tm_acme_api", "tm_globex_web"]
    assert info["kinds"] == {
        "org_acme": "organization",
        "tm_acme_api": "project",
        "tm_globex_web": "project",
    }


def test_hooks_install_can_pin_a_project(tmp_path: Path) -> None:
    home, orgs = two_organizations(tmp_path)
    repo = find_repo(orgs["acme"].repo)
    assert repo is not None
    installed = hooks.install_claude_code(repo, "agatha", None, "tm_globex_web")
    settings = json.loads(installed.written[0].read_text())
    command = settings["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    assert command == "AGATHA_PROJECT=tm_globex_web agatha hook claude-code SessionStart"
    assert installed.mcp_command.endswith("mcp --tool claude-code --project tm_globex_web")


# -- migration of an existing team log (spec 08, "Migration", steps 3-4) ---------------


def test_a_team_moved_into_its_organization_keeps_its_keys(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = Home(tmp_path / "luis")
    config = home.init("n_luis_mac")
    team = Team("tm_example", "p_luis")
    seed = SQLiteEventStore(":memory:")
    team.create(seed)
    team.grant(seed, "p_luis", "admin")
    remote = bare_remote(tmp_path / "log.git")
    (tmp_path / "seed").mkdir()
    seed_log(remote, seed.valid_events(), tmp_path / "seed")
    join(home, remote, "p_luis")
    repo = tmp_path / "agathaos"
    repo.mkdir()
    git(repo, "init", "-q", "--initial-branch=main")
    git(repo, "remote", "add", "origin", "git@github.com:agathaos-dev/agathaos.git")
    assert main(["--home", str(home.root), "repo", "link", "--path", str(repo)]) == 0
    with TeamNode(home, "tm_example") as node:
        team.register_node(node.store, node.key_draft())
        team.register_node(node.store, node.encryption_key_draft())
        node.sync()
        before = node.state().as_dict()
    old_key = home.public_key(config)
    with TeamNode(home, "tm_example") as node:
        assert verify(node).ok

    assert main(["--home", str(home.root), "team", "upgrade"]) == 2
    assert "names no organization" in capsys.readouterr().err
    with TeamNode(home, "tm_example") as node:
        team.submit(
            node.store,
            "team.organization_set",
            {"organization": "org_example", "project_event": "sha256:" + "7" * 64},
        )
        node.sync()
    assert main(["--home", str(home.root), "team", "upgrade"]) == 0

    config = home.load()
    assert config.teams["tm_example"].organization == "org_example"
    assert home.public_key(config, "org_example") == old_key  # no re-registration
    assert not home.key_path(config.node).exists()  # moved, not copied
    assert read_link(repo).organization == "org_example"
    with TeamNode(home, "tm_example") as node:
        assert verify(node).ok
    with TeamNode(home, "tm_example") as node:
        assert node.node_key_registered() and node.encryption_key_registered()
        actor = node.emitter.system_actor("test")
        data = {"severity": 1, "reason": "x", "anchors": []}
        _, stored = node.emitter.emit("signal.raised", actor, data)
        assert stored.status is Status.VALID  # signed with the kept key
        after = node.state().as_dict()
    assert after["team"]["organization"] == "org_example"
    assert {k: before[k] for k in ("keys", "persons", "roles")} == {
        k: after[k] for k in ("keys", "persons", "roles")
    }


def test_join_takes_the_organization_its_log_names(tmp_path: Path) -> None:
    team = Team("tm_kyc", "p_bruno")
    seed = SQLiteEventStore(":memory:")
    team.create(seed)
    team.grant(seed, "p_bruno", "admin")
    team.submit(
        seed,
        "team.organization_set",
        {"organization": "org_bank", "project_event": "sha256:" + "8" * 64},
    )
    remote = bare_remote(tmp_path / "log.git")
    (tmp_path / "seed").mkdir()
    seed_log(remote, seed.valid_events(), tmp_path / "seed")
    home = Home(tmp_path / "bruno")
    home.init("n_bruno_mac")
    join(home, remote, "p_bruno")
    config = home.load()
    assert config.teams["tm_kyc"].organization == "org_bank"
    assert home.key_path(config.node, "org_bank").exists()
    other = Home(tmp_path / "other")
    other.init("n_other")
    with pytest.raises(ConfigError, match="names organization org_bank, not org_other"):
        join(other, remote, "p_bruno", "org_other")
