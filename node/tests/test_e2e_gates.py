"""End to end in Chromium: configure a gate in Settings, then see a violation (phase 5, T6).

The founder signs, in its Decision view, a decision an agent proposed with a
`must_not_depend` rule, so its rule version is in force. In Settings → Gates the
founder configures a strict `close` gate that lists that rule version, with this
computer's key as its trusted evaluator: a `gate.configured` draft signed with
Chromium's virtual authenticator (decision 0089). Then a `gate.evaluated` with a
structural violation, seeded through the test kit as the node's system actor
(not the scanner), shows in the Decision view and in the Task view with its
anchor linked to file and line (decision 0088).
"""

from pathlib import Path

import httpx2
import pytest
from agatha_node.config import Home
from e2ekit import Cli, Device, seed, sign_on_page
from playwright.sync_api import Page, Playwright, expect
from test_e2e_members import open_settings, signed_from_settings
from test_e2e_phase4 import TEAM, found_team, path_of, sign_from_decision, state_doc

pytestmark = pytest.mark.e2e

REPO = "github.com/acme/api"
SHA = "c2" * 20
RULE = {"kind": "must_not_depend", "from": "src/payments/**", "to": "src/inventory/**"}
SUBJECT = "Payments stay out of inventory"
AGENT = {"kind": "agent", "person": "p_luis", "tool": "claude-code"}
CI = {"kind": "system", "source": "agatha-scan"}
LINE_URL = f"https://github.com/acme/api/blob/{SHA}/src/payments/pay.py#L12"


def signed_from_cli(cli: Cli, page: Page, *argv: str) -> None:
    """A draft the CLI makes, signed on the Sign page of the open session."""
    short, _ = cli.draft(*argv)
    assert short is not None
    page.goto(f"http://localhost:{cli.port}/sign")
    sign_on_page(page, short)


def test_configure_a_gate_and_see_a_violation_in_chromium(
    served: Cli, playwright: Playwright, tmp_path: Path
) -> None:
    cli = served
    port = cli.port
    key = Home(cli.home).load().key
    browser = playwright.chromium.launch()
    try:
        page = Device(browser).page
        found_team(cli, page, tmp_path)
        signed_from_cli(cli, page, "initiative", "create", "--title", "Phase 5", "--repo", REPO)
        [initiative] = state_doc(cli)["initiatives"]
        signed_from_cli(
            cli, page, "task", "create", "--initiative", initiative, "--title", "Pay without stock"
        )
        [task] = state_doc(cli)["tasks"]

        # An agent proposes a decision that carries a rule; the founder signs it.
        decision = seed(
            cli,
            TEAM,
            "decision.proposed",
            AGENT,
            {
                "subject": SUBJECT,
                "alternatives": ["enforce", "allow"],
                "recommended": 0,
                "scope": initiative,
                "anchors": [],
                "rule": RULE,
            },
        )
        page.goto(f"http://localhost:{port}{path_of(decision)}")
        expect(page.get_by_test_id("rule-not-in-force")).to_have_text(
            "Not in force: the decision is proposed."
        )
        sign_from_decision(page, "Sign: enforce (recommended)", path_of(decision))
        rule = page.get_by_test_id("rule")
        # The rule's code and version wait in its Technical details (P15.22).
        technical = rule.get_by_test_id("technical")
        expect(technical).to_contain_text(
            "must_not_depend from=src/payments/** to=src/inventory/**"
        )
        expect(technical).to_contain_text(decision)
        expect(rule.get_by_test_id("rule-in-force")).to_have_text("in force")

        # Settings → Gates: a strict close gate on that rule, this computer trusted.
        open_settings(page, "Gates")
        form = page.get_by_test_id("configure-gate")
        form.get_by_label("Point").select_option("close")
        form.get_by_label(SUBJECT).check()
        form.get_by_label("Strict: count only the evaluations of its trusted evaluators").check()
        form.get_by_label(f"{key} (n_luis_mac · p_luis)").check()
        form.get_by_role("button", name="Configure gate").click()
        signed_from_settings(page, port, "Gates")
        configured = page.get_by_test_id("configured-gate")
        expect(configured).to_have_count(1)
        expect(configured).to_contain_text("close gate")
        expect(configured).to_contain_text("strict")
        expect(configured.get_by_test_id("gate-rules")).to_contain_text(f"{SUBJECT} in force")
        expect(configured.get_by_test_id("evaluators")).to_have_text(
            f"Trusted evaluators: {key} (n_luis_mac · p_luis)."
        )
        [gate] = state_doc(cli)["gates"]

        # A CI evaluation finds a dependency the rule forbids (seeded, not scanned).
        violation = {
            "rule": decision,
            "kind": "must_not_depend",
            "reason": "reference",
            "from": "src/payments/pay.py",
            "to": "src/inventory/stock.py",
            "references": 1,
            "anchors": [
                {"kind": "file", "repo": REPO, "path": "src/payments/pay.py", "commit": SHA,
                 "line": 12},
                {"kind": "symbol", "repo": REPO, "symbol": "inventory/stock().", "commit": SHA},
            ],
        }  # fmt: skip
        evaluation = seed(
            cli,
            TEAM,
            "gate.evaluated",
            CI,
            {
                "gate": gate,
                "target": task,
                "commit": SHA,
                "scanner_version": "0.1.0",
                "index_hash": "sha256:" + "4" * 64,
                "rule_versions": [decision],
                "result": "failed",
                "violations": [violation],
            },
        )

        # The Decision view: the evaluation, trusted, with its anchor linked to the line.
        page.goto(f"http://localhost:{port}{path_of(decision)}")
        listed = page.get_by_test_id("gate")
        expect(listed.get_by_test_id("gate-result")).to_have_text("Pay without stock: failed")
        shown = listed.get_by_test_id("evaluation")
        expect(shown).to_have_count(1)
        expect(shown).to_contain_text("trusted evaluator")
        expect(shown.get_by_test_id("violation")).to_contain_text(
            "src/payments/pay.py references src/inventory/stock.py (1 references)."
        )
        link = shown.get_by_role("link", name=f"src/payments/pay.py:12 @{SHA[:8]}")
        expect(link).to_have_attribute("href", LINE_URL)

        # The Task view: the same evaluation behind the close gate's result.
        shown.get_by_role("link", name="Pay without stock").click()
        expect(page.get_by_role("heading", level=1, name="Pay without stock")).to_be_visible()
        result = page.get_by_test_id("gate-result")
        expect(result).to_contain_text("Pay without stock: failed")
        anchor = result.get_by_role("link", name=f"src/payments/pay.py:12 @{SHA[:8]}")
        expect(anchor).to_have_attribute("href", LINE_URL)
        expect(page.get_by_test_id("state")).to_have_text("Open")
    finally:
        browser.close()

    state = httpx2.get(f"http://127.0.0.1:{port}/api/t/{TEAM}/state", timeout=5).json()
    assert state["invalid_by_authority"] == []
    doc = state_doc(cli)
    assert doc["gates"][gate] == {
        "point": "close",
        "rules": [decision],
        "strict": True,
        "evaluators": [key],
        "enforces": [decision],
    }
    assert doc["rules"][decision]["in_force"] is True
    assert doc["gate_results"][gate][task] == {"result": "failed", "evaluation": evaluation}
