"""The Shortcut client and labels (docs/decisions/0123), against fixtures only."""

import json
from pathlib import Path

import pytest
from agatha_shortcut import (
    BudgetSpent,
    RateLimited,
    ShortcutError,
    check_relabel,
    label_names,
    relabel,
    state_label,
)
from agatha_shortcut.record import STORY_FIELDS, RecordingRefused, dumps, record_epic
from shortcutkit import FIXTURES, TOKEN, Workspace


def test_search_sends_the_documented_body_and_header() -> None:
    workspace = Workspace()
    with workspace.client() as client:
        stories = client.search_stories(500, None)
        later = client.search_stories(500, "2026-10-25T14:05:00Z")
    assert [s["id"] for s in stories] == [101, 102, 103, 104]
    assert stories[0]["description"].startswith("## Scope")
    assert [s["id"] for s in later] == [102, 103, 104]  # updated_at_start is inclusive
    first, second = (json.loads(r.content) for r in workspace.requests)
    assert first == {"epic_ids": [500], "includes_description": True}
    assert second["updated_at_start"] == "2026-10-25T14:05:00Z"
    assert all(r.url.host == "api.app.shortcut.com" for r in workspace.requests)
    assert all(r.headers["shortcut-token"] == TOKEN for r in workspace.requests)


def test_set_labels_sends_the_whole_set_and_returns_the_story() -> None:
    workspace = Workspace()
    with workspace.client() as client:
        story = client.story(103)
        sent = relabel(label_names(story), state_label("in_review"))
        answered = client.set_labels(103, sent)
    assert sent == ["spike", "agatha:in_review"]
    put = workspace.requests[-1]
    assert put.method == "PUT" and put.url.path == "/api/v3/stories/103"
    assert json.loads(put.content) == {"labels": [{"name": "spike"}, {"name": "agatha:in_review"}]}
    assert check_relabel(sent, label_names(answered)) == []


def test_a_merging_put_is_seen_in_the_answer() -> None:
    """If `labels` added to the story's labels instead of replacing them, the old
    `agatha:` label would stay: the answer shows it."""
    workspace = Workspace(labels_semantics="merge")
    with workspace.client() as client:
        sent = relabel(label_names(client.story(103)), state_label("done"))
        answered = client.set_labels(103, sent)
    assert check_relabel(sent, label_names(answered)) == ["kept 'agatha:open'"]


def test_relabel_keeps_the_teams_labels_in_order() -> None:
    names = ["agatha:open", "bug", "agatha:in_progress", "p1"]
    assert relabel(names, "agatha:done") == ["bug", "p1", "agatha:done"]
    assert check_relabel(["bug", "agatha:done"], ["agatha:done"]) == ["dropped 'bug'"]


def test_rate_limit_and_budget() -> None:
    workspace = Workspace()
    workspace.answers = [429]
    with workspace.client() as client, pytest.raises(RateLimited):
        client.search_stories(500, None)
    with Workspace().client(budget=2) as client:
        client.story(101)
        client.story(102)
        with pytest.raises(BudgetSpent):
            client.story(103)
        assert client.requests == 2


@pytest.mark.parametrize("status", [401, 403, 404, 422, 500])
def test_errors_never_carry_the_token(status: int) -> None:
    workspace = Workspace()
    workspace.answers = [status]
    with workspace.client() as client, pytest.raises(ShortcutError) as raised:
        client.story(101)
    assert TOKEN not in str(raised.value)
    assert str(status) in str(raised.value)


def test_fixtures_carry_no_token() -> None:
    """Fixtures are recorded with the token stripped (fixtures/README.md)."""
    for path in sorted(FIXTURES.glob("*.json")):
        assert "token" not in path.read_text(encoding="utf-8").lower(), path


def test_the_fixtures_say_they_are_synthetic() -> None:
    assert Workspace().synthetic is True


@pytest.mark.parametrize("semantics", ["replace", "merge"])
def test_a_recording_settles_the_labels_semantics(semantics: str, tmp_path: Path) -> None:
    workspace = Workspace(labels_semantics=semantics)
    with workspace.client() as client:
        doc = record_epic(client, 500, "2026-10-27T18:00:00Z", probe_story=101)
    assert doc["synthetic"] is False and doc["epic"] == 500
    assert doc["labels_semantics"] == semantics
    assert [s["id"] for s in doc["stories"]] == [101, 102, 103, 104]
    assert set(doc["stories"][0]) <= set(STORY_FIELDS)
    assert doc["probe"]["labels_before"] == ["backend"]
    if semantics == "replace":
        assert workspace.labels_of(101) == ["backend"]  # the story ends as it began
    else:
        assert workspace.labels_of(101) == ["backend", "agatha:probe"]
    path = tmp_path / "recorded.json"
    path.write_text(dumps(doc, TOKEN), encoding="utf-8")
    replayed = Workspace(path)  # a recording is a fixture
    assert replayed.synthetic is False and replayed.labels_semantics == semantics


def test_a_recording_without_a_probe_leaves_the_semantics_unknown() -> None:
    workspace = Workspace()
    with workspace.client() as client:
        doc = record_epic(client, 500, "2026-10-27T18:00:00Z")
    assert doc["labels_semantics"] == "unknown" and "probe" not in doc
    assert [r.method for r in workspace.requests] == ["POST"]  # nothing written


def test_a_recording_with_the_token_is_refused() -> None:
    workspace = Workspace()
    workspace.stories[101]["description"] = f"token {TOKEN}"
    with workspace.client() as client:
        doc = record_epic(client, 500, "2026-10-27T18:00:00Z")
    with pytest.raises(RecordingRefused):
        dumps(doc, TOKEN)
