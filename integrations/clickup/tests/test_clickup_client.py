"""The ClickUp client (docs/decisions/0188), against fixtures only."""

import json

import httpx2
import pytest
from agatha_clickup import BudgetSpent, ClickUpClient, ClickUpError, RateLimited, TaskFilter
from agatha_clickup.record import RecordingRefused, dumps, record_list
from clickupkit import FIXTURES, TOKEN, Workspace


def test_the_hierarchy_with_folderless_lists_and_the_documented_header() -> None:
    workspace = Workspace()
    with workspace.client() as client:
        [team] = client.workspaces()
        [space] = client.spaces(team["id"])
        [folder] = client.folders(space["id"])
        in_folder = client.folder_lists(folder["id"])
        folderless = client.folderless_lists(space["id"])
    assert team["name"] == "Agatha test" and space["name"] == "Product"
    assert [x["name"] for x in in_folder] == ["Sprint 1"]
    assert [x["name"] for x in folderless] == ["Inbox", "Backlog"]
    paths = [s.path for s in workspace.seen]
    assert paths == [
        "/api/v2/team",
        "/api/v2/team/9001/space",
        "/api/v2/space/7001/folder",
        "/api/v2/folder/6001/list",
        "/api/v2/space/7001/list",
    ]
    assert all(s.token == TOKEN for s in workspace.seen)  # no "Bearer" prefix
    assert workspace.seen[1].param("archived") == ["false"]


def test_tasks_include_subtasks_and_markdown_and_skip_archived_and_closed() -> None:
    workspace = Workspace()
    with workspace.client() as client:
        page = client.tasks("5001")
        closed = client.tasks("5001", filters=TaskFilter(include_closed=True))
    assert [t["id"] for t in page.tasks] == ["86a1", "86a2", "86a4"]
    assert page.last_page
    assert page.tasks[0]["markdown_description"].startswith("## Scope")
    assert page.tasks[2]["parent"] == "86a1"
    assert [t["id"] for t in closed.tasks] == ["86a1", "86a2", "86a3", "86a4"]
    sent = workspace.seen[0]
    assert sent.param("subtasks") == ["true"]
    assert sent.param("include_markdown_description") == ["true"]
    assert sent.param("include_closed") == ["false"]


def test_filters_are_sent_as_the_documentation_writes_them() -> None:
    workspace = Workspace()
    with workspace.client() as client:
        by_status = client.tasks("5001", filters=TaskFilter(statuses=["in progress"]))
        by_tag = client.tasks("5001", filters=TaskFilter(tags=["backend"]))
        by_person = client.tasks("5001", filters=TaskFilter(assignees=["102"]))
    assert [t["id"] for t in by_status.tasks] == ["86a2"]
    assert [t["id"] for t in by_tag.tasks] == ["86a1", "86a4"]
    assert [t["id"] for t in by_person.tasks] == ["86a2"]
    assert workspace.seen[0].param("statuses[]") == ["in progress"]
    assert workspace.seen[1].param("tags[]") == ["backend"]
    assert workspace.seen[2].param("assignees[]") == ["102"]


def test_paging_reads_one_page_per_request() -> None:
    workspace = Workspace()
    with workspace.client() as client:
        first = client.tasks("5003", 0)
        second = client.tasks("5003", 1)
    assert len(first.tasks) == 100 and not first.last_page
    assert len(second.tasks) == 30 and second.last_page
    assert [s.param("page") for s in workspace.seen] == [["0"], ["1"]]


def test_updated_after_filters_on_date_updated() -> None:
    workspace = Workspace()
    with workspace.client() as client:
        assert client.tasks("5001", updated_after_ms=1793700060000).tasks[0]["id"] == "86a4"
        workspace.edit("86a1", name="Sign in with a passkey")
        assert [t["id"] for t in client.tasks("5001", updated_after_ms=1793700120000).tasks] == [
            "86a1"
        ]
    assert workspace.seen[0].param("date_updated_gt") == ["1793700060000"]


def test_set_status_puts_the_status_name_and_answers_the_task() -> None:
    workspace = Workspace()
    with workspace.client() as client:
        task = client.set_status("86a1", "in progress")
        with pytest.raises(ClickUpError) as refused:
            client.set_status("86a1", "not a status of the list")
    assert task["status"]["status"] == "in progress"
    put = workspace.seen[0]
    assert (put.method, put.path, put.body) == (
        "PUT",
        "/api/v2/task/86a1",
        {"status": "in progress"},
    )
    assert put.token == TOKEN
    assert "400" in str(refused.value)


def test_errors_never_carry_the_token() -> None:
    workspace = Workspace()
    workspace.answers = [429]
    with workspace.client(budget=2) as client:
        with pytest.raises(RateLimited):
            client.workspaces()
        client.workspaces()
        with pytest.raises(BudgetSpent):
            client.workspaces()
    bad = Workspace()
    with ClickUpClient("pk_wrong", transport=httpx2.MockTransport(bad.handle)) as client:
        with pytest.raises(ClickUpError) as refused:
            client.workspaces()
    assert "pk_wrong" not in str(refused.value) and "agatha clickup token" in str(refused.value)
    with workspace.client() as client, pytest.raises(ClickUpError):
        client.tasks("../team")  # never a path outside the API


def test_a_recording_has_the_fixture_format_and_never_the_token() -> None:
    workspace = Workspace()
    with workspace.client(budget=100) as client:
        doc = record_list(client, "9001", "7001", "5001", "2026-11-03T12:00:00Z")
    assert doc["synthetic"] is False
    assert [t["id"] for t in doc["tasks"]] == ["86a1", "86a2", "86a3", "86a4"]
    assert doc["folderless_lists"] == [
        {"id": "5002", "name": "Inbox"},
        {"id": "5003", "name": "Backlog"},
    ]
    assert doc["probes"]["date_updated_gt"]["exclusive"] is True
    assert doc["probes"]["statuses_param"]["bracketed_count"] == 2
    json.loads(dumps(doc, TOKEN))
    with pytest.raises(RecordingRefused):
        dumps({**doc, "leak": TOKEN}, TOKEN)


def test_no_fixture_carries_a_token() -> None:
    for path in FIXTURES.glob("*.json"):
        assert "pk_" not in path.read_text(encoding="utf-8")
