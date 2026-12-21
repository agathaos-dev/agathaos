"""End to end in Chromium: "Return to this decision" from the Decisions map, on a
scratch project and a scratch repository (task "Decision graph (4/4)"; decisions
2b48a131 and 1b7ac920, decision record 0196).

The founder (decider and dev) signs three decisions, A, B and C, each implemented by
a task whose work is squash-merged into `main` of a real git repository and recorded
as a delivery. On the map, A's panel offers the return; its dialog lists B's and C's
merges, keeps "Sign with passkey" disabled until A's short id is typed, and signs the
return decision, its signature and its task with one passkey prompt (the virtual
authenticator's sign count rises by one). An agent then runs the plan of the task's
brief in a clean checkout, pushing a branch whose tree is A's merge commit's; `main`
is untouched until a person merges that branch (the revert PR). After the merge the
map shows the return's arrow to A and B and C reverted.

`AGATHA_SCREENS=<folder>` also writes the run's screenshots to `web/.screens/<folder>/`
(ignored by git), the demo of the pull request.
"""

import os
from pathlib import Path
from urllib.parse import quote, unquote

import httpx2
import pytest
from agatha_node.config import Home
from e2ekit import Cli, Device, seed
from nodekit import git
from playwright.sync_api import Page, Playwright, expect
from test_e2e_briefs import signed
from test_e2e_phase4 import TEAM, found_team, state_doc
from test_e2e_return import TRAILER, Repo

pytestmark = pytest.mark.e2e

REPO = "github.com/acme/api"
AGENT = {"kind": "agent", "tool": "claude-code"}
GITHUB = {"kind": "system", "source": "github"}
SCREENS = os.environ.get("AGATHA_SCREENS")


def shot(page: Page, name: str, whole: bool = True) -> None:
    if SCREENS:
        folder = Path(__file__).resolve().parents[2] / "web" / ".screens" / SCREENS
        folder.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(folder / f"{name}.png"), full_page=whole)


def merged(cli: Cli, number: int, task: str, commit: str) -> None:
    """The forge saw the task's PR merge at `commit`, as GitHub ingestion records it."""
    data = {
        "kind": "pr_merged",
        "repo": REPO,
        "ref": number,
        "task": task,
        "merge_commit": commit,
        "anchors": [{"kind": "pr", "repo": REPO, "number": number}],
    }
    seed(cli, TEAM, "delivery.observed", GITHUB, data)


def work(cli: Cli, page: Page, initiative: str, subject: str) -> tuple[str, str]:
    """A decision an agent proposed and the founder signed, and a task implementing it."""
    data = {
        "subject": subject,
        "alternatives": ["yes", "no"],
        "recommended": 0,
        "scope": "team",
        "anchors": [],
    }
    decision = seed(cli, TEAM, "decision.proposed", AGENT, data)
    signed(cli, page, "decision", "sign", decision[7:15], "--choice", "0")
    title = f"Do {subject}"
    signed(
        cli, page, "task", "create", "--initiative", initiative, "--title", title,
        "--implements", decision[7:15],
    )  # fmt: skip
    [task] = [t for t, v in state_doc(cli)["tasks"].items() if v["title"] == title]
    return decision, task


def test_return_to_a_decision_from_the_map_in_chromium(
    served: Cli, playwright: Playwright, tmp_path: Path
) -> None:
    cli = served
    base = f"http://localhost:{cli.port}"
    token = Home(cli.home).load().api_token
    repo = Repo(tmp_path)
    browser = playwright.chromium.launch()
    try:
        device = Device(browser)
        page = device.page
        page.set_viewport_size({"width": 1280, "height": 900})
        found_team(cli, page, tmp_path)
        # The plan travels as the task's brief, sealed for the initiative's readers.
        signed(cli, page, "key", "register", "--encryption")
        initiative = signed(
            cli, page, "initiative", "create", "--title", "Payments", "--repo", REPO
        )
        changes = {
            "a": {"shared.txt": "one\nTWO\nthree\n", "a.txt": "a\n"},
            "b": {"shared.txt": "one\nTWO\nTHREE\n", "b.txt": "b\n"},
            "c": {"b.txt": "b and c\n", "c.txt": "c\n"},
        }
        decisions, commits = {}, {}
        for number, name in enumerate(changes, start=1):
            decision, task = work(cli, page, initiative, f"Use {name.upper()}")
            commits[name] = repo.squash(name, number, changes[name])
            merged(cli, number, task, commits[name])
            decisions[name] = decision
        a = decisions["a"]

        # A's panel offers the return: two merges after its point.
        page.goto(f"{base}/decisions?project={TEAM}&decision={quote(a, safe='')}")
        panel = page.get_by_test_id("dmap-panel")
        expect(panel.get_by_test_id("return-summary")).to_have_text(
            "A return would revert 2 merges after its point."
        )
        button = panel.get_by_role("button", name="Return to this decision")
        button.scroll_into_view_if_needed()  # the panel scrolls on its own beside the map
        shot(page, "1-map-panel", whole=False)

        # The dialog: what is undone, the warning, and the typed confirmation.
        button.click()
        dialog = page.get_by_role("alertdialog")
        expect(dialog.get_by_test_id("return-merge")).to_have_count(2)
        expect(dialog.get_by_test_id("return-merges-title")).to_have_text(
            "Merges to revert, newest first (2)"
        )
        expect(dialog.get_by_test_id("return-decisions")).to_contain_text("Use C")
        expect(dialog.get_by_test_id("return-decisions")).to_contain_text("Use B")
        expect(dialog.get_by_test_id("return-warning")).to_contain_text(
            "Merging that pull request removes their code from the default branch."
        )
        initiative_box = dialog.get_by_role("combobox", name="Initiative of the return task")
        expect(initiative_box).to_have_value(initiative_of(cli, a))  # A's own, by default
        sign = dialog.get_by_role("button", name="Sign with passkey")
        expect(sign).to_be_disabled()
        shot(page, "2-dialog", whole=False)
        confirm = dialog.get_by_role("textbox", name=f"Type {a[7:15]} to confirm")
        confirm.fill(decisions["b"][7:15])
        expect(sign).to_be_disabled()
        confirm.fill(a[7:15])
        expect(sign).to_be_enabled()
        shot(page, "3-dialog-confirmed", whole=False)
        if SCREENS:  # the same dialog in the dark theme, for the review
            page.emulate_media(color_scheme="dark")
            shot(page, "3-dialog-confirmed-dark", whole=False)
            page.emulate_media(color_scheme="light")

        # One passkey prompt signs the three drafts.
        [credential] = device.credentials()
        before = credential["signCount"]
        sign.click()
        done = dialog.get_by_test_id("return-done")
        expect(done).to_be_visible()
        assert device.credentials()[0]["signCount"] == before + 1
        shot(page, "4-signed", whole=False)
        href = done.get_by_role("link", name="Open the return task").get_attribute("href")
        assert href is not None
        return_task = unquote(href.rsplit("/", 1)[1])
        dialog.get_by_role("button", name="Close").click()
        expect(page.get_by_role("alertdialog")).to_have_count(0)
        expect(button).to_be_focused()

        # The map shows the return, its arrow to A; nothing is reverted yet.
        doc = state_doc(cli)
        [back] = [d for d, v in doc["decisions"].items() if v.get("returns_to") == a]
        assert doc["tasks"][return_task]["implements"] == [back]
        page.goto(f"{base}/decisions?project={TEAM}")
        edges = page.get_by_test_id("dmap-edge")
        expect(edges.and_(page.locator('[data-kind="returns_to"]'))).to_have_count(1)
        expect(edges.and_(page.locator('[data-kind="reverts"]'))).to_have_count(0)
        shot(page, "5-map-return-signed")

        # The agent: the plan from the task's brief, run in a clean checkout.
        task_view = httpx2.get(
            f"{base}/api/t/{TEAM}/tasks/{quote(return_task, safe='')}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
        assert task_view.status_code == 200, task_view.text
        brief = task_view.json()["brief"]
        assert brief["state"] == "available", brief
        checkout = repo.run_plan(str(brief["text"]))
        branch = f"agatha/return-{a[7:15]}"
        assert repo.tree(f"origin/{branch}", checkout) == repo.tree(commits["a"])
        assert git(checkout, "rev-parse", "origin/main") == commits["c"]  # main untouched
        log = git(checkout, "log", "--format=%B%x00", "origin/main..HEAD").split("\0")
        assert all(m.strip().endswith(TRAILER) for m in log if m.strip())

        # A person merges the revert PR; the forge records it for the return's task.
        git(repo.work, "fetch", "-q", "origin")
        git(repo.work, "merge", "-q", "--no-ff", "-m", f"Merge {branch} (#4)", f"origin/{branch}")
        merge = repo.push()
        assert repo.tree(merge) == repo.tree(commits["a"])
        merged(cli, 4, return_task, merge)

        # The map after the merge: B and C reverted by the return, A kept.
        page.goto(f"{base}/decisions?project={TEAM}&decision={quote(back, safe='')}")
        expect(edges.and_(page.locator('[data-kind="reverts"]'))).to_have_count(2)
        # Each row's node is drawn on the rails, its mark named by the decision.
        for name in ("b", "c"):
            mark = page.locator(f'.dmap-mark[data-id="{decisions[name]}"]')
            expect(mark.locator(".dmap-reverted")).to_have_count(1)
        expect(page.locator(f'.dmap-mark[data-id="{a}"] .dmap-reverted')).to_have_count(0)
        expect(page.get_by_test_id("panel-returns-to")).to_contain_text("Use A")
        shot(page, "6-map-after-revert-merge")
    finally:
        browser.close()

    doc = state_doc(cli)
    assert doc["decisions"][back]["returns_to"] == a
    assert doc["decisions"][back]["reverted_by"] == []
    assert doc["decisions"][decisions["b"]]["reverted_by"] == [back]
    assert doc["decisions"][decisions["c"]]["reverted_by"] == [back]
    assert doc["decisions"][a]["reverted_by"] == []
    assert doc["invalid_by_authority"] == []


def initiative_of(cli: Cli, decision: str) -> str:
    """The initiative of the first task implementing `decision`: the return's default."""
    doc = state_doc(cli)
    task = doc["decisions"][decision]["implemented_by"][0]
    return str(doc["tasks"][task]["initiative"])
