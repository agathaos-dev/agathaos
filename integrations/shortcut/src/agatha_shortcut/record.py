"""Recording a real Shortcut workspace as a test fixture (`agatha shortcut record`).

The fixtures in `tests/fixtures` are synthetic, shaped from the v3 documentation,
until someone records a real workspace. A recording has the same format:
the stories of one epic as `POST /api/v3/stories/search` answers them, trimmed
to the fields the connector reads, with `"synthetic": false`.

With a probe story, the recording also settles what the documentation leaves
open: whether `PUT /api/v3/stories/{id}` with `labels` replaces the story's labels
or adds to them. The probe writes on that story: it adds `agatha:probe`, then
sends the story's labels as they were. If `labels` replaces, the story ends as it
began; if it adds, `agatha:probe` stays and must be removed by hand.

No header is recorded, and a recording that contains the token is refused.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from agatha_shortcut.client import ShortcutClient
from agatha_shortcut.labels import label_names

PROBE = "agatha:probe"
STORY_FIELDS = (
    "entity_type",
    "id",
    "name",
    "description",
    "epic_id",
    "archived",
    "app_url",
    "labels",
    "label_ids",
    "updated_at",
)
LABEL_FIELDS = ("entity_type", "id", "name", "color", "archived")


class RecordingRefused(Exception):
    """The recording would carry the token."""


def trim_story(story: Mapping[str, Any]) -> dict[str, Any]:
    trimmed = {k: story[k] for k in STORY_FIELDS if k in story}
    if isinstance(trimmed.get("labels"), list):
        trimmed["labels"] = [
            {k: label[k] for k in LABEL_FIELDS if k in label}
            for label in trimmed["labels"]
            if isinstance(label, dict)
        ]
    return trimmed


def probe_labels(client: ShortcutClient, story_id: int) -> dict[str, Any]:
    """Add `agatha:probe` to a story, then send its labels as they were: what the
    story keeps says whether `labels` replaces (`replace`) or adds (`merge`)."""
    before = [n for n in label_names(client.story(story_id)) if n != PROBE]
    with_probe = label_names(client.set_labels(story_id, [*before, PROBE]))
    answered = label_names(client.set_labels(story_id, before))
    return {
        "story": story_id,
        "labels_before": before,
        "after_adding_probe": with_probe,
        "after_sending_labels_before": answered,
        "labels_semantics": "merge" if PROBE in answered else "replace",
    }


def record_epic(
    client: ShortcutClient, epic_id: int, recorded_at: str, probe_story: int | None = None
) -> dict[str, Any]:
    """A fixture of one epic's stories; with `probe_story`, also the labels probe."""
    stories = client.search_stories(epic_id, None)
    doc: dict[str, Any] = {
        "synthetic": False,
        "recorded_at": recorded_at,
        "epic": epic_id,
        "labels_semantics": "unknown",
        "stories": [trim_story(s) for s in sorted(stories, key=lambda s: int(s["id"]))],
    }
    if probe_story is not None:
        probe = probe_labels(client, probe_story)
        doc["labels_semantics"] = probe["labels_semantics"]
        doc["probe"] = probe
    return doc


def dumps(doc: Mapping[str, Any], token: str) -> str:
    """The recording as fixture text. Raises RecordingRefused if the token is in it."""
    text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    if token and token in text:
        raise RecordingRefused("the recording contains the Shortcut token; nothing written")
    return text
