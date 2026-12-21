"""The web's "Return to this decision" dialog reads `web/src/fixtures/decision-return-plan.json`:
the node's return plan (`agatha_node.returns.plan`, what
`GET /api/t/{team}/decisions/{id}/return-plan` answers) of each decision of core's Map
log (core/tests/test_decision_graph.py) that has a merge to revert. Regenerate with
`PYTHONPATH=core/tests uv run python node/tests/test_web_return_fixture.py`.
"""

import json
from typing import Any

from agatha_core.decision_graph import NoPoint
from agatha_node import returns
from test_decision_graph import WEB_FIXTURES, Map

FIXTURE = WEB_FIXTURES / "decision-return-plan.json"


def plans() -> dict[str, Any]:
    graph = Map().graph()
    shown: dict[str, Any] = {}
    for decision in graph["decisions"]:
        try:
            shown[decision["id"]] = returns.plan(graph, decision["id"])
        except (NoPoint, returns.NothingAfter):
            continue
    return shown


def test_the_web_return_plans_are_node_output() -> None:
    shown = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert shown == json.loads(json.dumps(plans())), (
        "regenerate: PYTHONPATH=core/tests uv run python node/tests/test_web_return_fixture.py"
    )


def test_the_plans_cover_what_the_dialog_shows() -> None:
    graph = Map().graph()
    subjects = {d["id"]: d["subject"] for d in graph["decisions"]}
    shown = plans()
    by_subject = {subjects[d]: plan for d, plan in shown.items()}
    # Pick has no task (the dialog must ask for an initiative) and a merge it cannot revert
    assert by_subject["Pick"]["initiative"] is None
    assert by_subject["Pick"]["unrevertable"] != []
    # Store v2's task is in an initiative, the default of the return's task
    assert by_subject["Store v2"]["initiative"] is not None
    # Sidebar has a point and nothing after it: no plan
    assert "Sidebar" not in by_subject


if __name__ == "__main__":
    FIXTURE.write_text(json.dumps(plans(), indent=2) + "\n", encoding="utf-8")
