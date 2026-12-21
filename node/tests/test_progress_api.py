"""The Progress view, as the node serves it (decision 0194).

`GET /api/t/{team}/progress` lists initiatives by completion with their dates,
tasks and indicators, computed by core from the State and the log; the node only
gives core its clock as "now". On a hosted node an observer signed in reads it,
and nobody reads it without a login.
"""

from pathlib import Path

import pytest
from agatha_core.store import SQLiteEventStore
from agatha_node.api import create_app
from agatha_node.config import Home
from agatha_node.team import join
from fastapi.testclient import TestClient
from nodekit import bare_remote, seed_log
from test_board_history_api import emitted, new_task
from test_hosted import HOSTED, TEAM, HostedTeam, client_of, login
from test_inbox_drafts import TEAM as LOCAL_TEAM
from test_inbox_drafts import World

NOW = 1_900_000_000_000


@pytest.fixture
def world(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> World:
    return World(tmp_path, capsys)


def test_progress_lists_initiatives_with_completion_and_tasks(world: World) -> None:
    started = new_task(world, "Started")
    new_task(world, "Waiting")
    emitted(world, "session.started", {"task": started, "trace_level": 2})
    response = world.client.get(f"/api/t/{LOCAL_TEAM}/progress", params={"utc_offset": -180})
    assert response.status_code == 200, response.text
    shown = response.json()
    assert shown["utc_offset_minutes"] == -180 and shown["stale_days"] == 14
    (initiative,) = [i for i in shown["initiatives"] if i["id"] == world.initiative]
    assert (initiative["done"], initiative["total"], initiative["percent"]) == (0, 2, 6)
    assert [t["percent"] for t in initiative["tasks"]] == [12.5, 0]
    assert initiative["wip"] == 1 and initiative["started"] is not None
    assert [t["title"] for t in initiative["tasks"]] == ["Started", "Waiting"]
    assert initiative["tasks"][0]["moved_by"]["type"] == "session.started"


def test_progress_parameters_are_bounded(world: World) -> None:
    url = f"/api/t/{LOCAL_TEAM}/progress"
    assert world.client.get(url, params={"utc_offset": 2000}).status_code == 422
    assert world.client.get(url, params={"stale_days": 0}).status_code == 422


def hosted_home(tmp_path: Path, team: HostedTeam) -> Home:
    """A hosted node with p_obs, an observer, who signs in with a passkey."""
    seed = SQLiteEventStore(":memory:")
    team.create(seed)
    team.add_person(seed, "p_obs", roles=("observer",))
    team.submit(seed, "person.added", {"person": "p_server", "name": "Server"})
    team.grant(seed, "p_server", "observer")
    remote = bare_remote(tmp_path / "log.git")
    seed_log(remote, seed.valid_events(), tmp_path)
    home = Home(tmp_path / "server")
    home.init("n_server")
    join(home, remote, "p_server")
    config = home.load()
    config.hosted = HOSTED
    home.save(config)
    return home


def test_an_observer_signed_in_reads_progress_and_nobody_without_a_login(tmp_path: Path) -> None:
    team = HostedTeam()
    home = hosted_home(tmp_path, team)
    anonymous = client_of(home)
    assert anonymous.get(f"/api/t/{TEAM}/progress").status_code == 401
    observer = client_of(home)
    assert login(observer, team.person("p_obs")).status_code == 200
    response = observer.get(f"/api/t/{TEAM}/progress")
    assert response.status_code == 200, response.text
    assert response.json()["initiatives"] == []


def test_progress_takes_now_from_the_node(tmp_path: Path) -> None:
    team = HostedTeam()
    home = hosted_home(tmp_path, team)
    client = TestClient(create_app(home, now_ms=lambda: NOW), base_url="https://testserver")
    client.headers["origin"] = HOSTED
    assert login(client, team.person("p_obs")).status_code == 200
    assert client.get(f"/api/t/{TEAM}/progress").json()["now"] == NOW
