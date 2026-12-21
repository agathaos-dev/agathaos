"""Shortcut tracker connector: the REST API client and the labels Agatha writes.

The node (`agatha_node.shortcut`) maps epics to initiatives, turns stories into
task proposals and computes the labels; this package only talks to Shortcut.
"""

from agatha_shortcut.client import (
    API,
    BUDGET,
    BudgetSpent,
    RateLimited,
    ShortcutClient,
    ShortcutError,
)
from agatha_shortcut.labels import check_relabel, is_agatha, label_names, relabel, state_label

__all__ = [
    "API",
    "BUDGET",
    "BudgetSpent",
    "RateLimited",
    "ShortcutClient",
    "ShortcutError",
    "check_relabel",
    "is_agatha",
    "label_names",
    "relabel",
    "state_label",
]
