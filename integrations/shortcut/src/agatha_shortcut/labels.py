"""The label Agatha writes on a story: `agatha:<state>`, the state Agatha computed
for the story's task or proposal (docs/specs/06-web-queues-connectors-report.md).

A story carries at most one `agatha:` label. Its other labels are the team's and
are kept as they are, in their order.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

PREFIX = "agatha:"


def state_label(state: str) -> str:
    return PREFIX + state


def is_agatha(name: str) -> bool:
    return name.startswith(PREFIX)


def label_names(story: Mapping[str, Any]) -> list[str]:
    """The names of a story's labels, in the order the API lists them."""
    labels = story.get("labels")
    if not isinstance(labels, list):
        return []
    return [str(label["name"]) for label in labels if isinstance(label, dict) and "name" in label]


def relabel(names: Sequence[str], wanted: str) -> list[str]:
    """The labels to send: the team's labels as they are, then `wanted`."""
    return [n for n in names if not is_agatha(n)] + [wanted]


def check_relabel(sent: Sequence[str], answered: Sequence[str]) -> list[str]:
    """What the story the API answered with lacks or keeps beyond the labels sent:
    nothing when the write took effect."""
    problems = [f"dropped {n!r}" for n in sent if n not in answered]
    problems += [f"kept {n!r}" for n in answered if n not in sent]
    return problems
