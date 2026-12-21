"""Shared parts of the browser end-to-end tests (phase 4 criteria).

`agatha serve` (in a thread) serves the built web app, the CLI makes drafts and
prints URLs, and Chromium signs with virtual authenticators: Chrome DevTools
Protocol `WebAuthn` (https://chromedevtools.github.io/devtools-protocol/tot/WebAuthn/),
through Playwright (pinned in pyproject.toml). Each `Device` is one browser
context with one authenticator, so a passkey lives on one device as it would.

Needs the built web app (`web/dist`, or `AGATHA_WEB_DIR`) and Playwright's
Chromium (`uv run playwright install chromium`). Without them the tests are
skipped, unless `AGATHA_E2E=1`, which makes them required (CI).
"""

import os
import re
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx2
import pytest
from agatha_node.cli import main
from agatha_node.config import Home
from agatha_node.serve import bind, make_server, web_dir
from playwright.sync_api import Browser, Page, Playwright, expect, sync_playwright

REQUIRED = os.environ.get("AGATHA_E2E") == "1"


def prerequisite(ok: bool, reason: str) -> None:
    if ok:
        return
    if REQUIRED:
        pytest.fail(f"AGATHA_E2E=1 but {reason}")
    pytest.skip(reason)


@pytest.fixture
def web() -> Path:
    found = web_dir(None)
    prerequisite(found is not None, "the web app is not built (cd web && pnpm build)")
    assert found is not None
    return found


@pytest.fixture
def playwright() -> Iterator[Playwright]:
    with sync_playwright() as p:
        executable = Path(p.chromium.executable_path)
        prerequisite(
            executable.exists(), "Chromium is missing (uv run playwright install chromium)"
        )
        yield p


class Cli:
    def __init__(self, home: Path, port: int, capsys: pytest.CaptureFixture[str]) -> None:
        self.home, self.port, self.capsys = home, port, capsys

    def __call__(self, *argv: str) -> str:
        return self.run(*argv)[0]

    def run(self, *argv: str) -> tuple[str, str]:
        """Run a command that succeeds; its stdout and stderr."""
        code = main(["--home", str(self.home), *argv])
        captured = self.capsys.readouterr()
        assert code == 0, captured.err
        assert "not running" not in captured.err and "without the web app" not in captured.err
        return captured.out, captured.err

    def draft(self, *argv: str) -> tuple[str | None, str]:
        """Run a draft command; return the short id it printed and the page URL."""
        out = self(*argv, "--port", str(self.port), "--no-open")
        short = re.search(r"^draft ([0-9a-f]{8})", out, re.M)
        url = re.search(r"http://localhost:\d+/\w+#[cs]=[A-Za-z0-9_-]+", out)
        assert url is not None, out
        return (short.group(1) if short else None), url.group(0)


@contextmanager
def serving(
    homes: Sequence[Home], web: Path, request: pytest.FixtureRequest
) -> Iterator[list[Cli]]:
    """`agatha serve` of each home, each on a port of its own, in threads."""
    bound = [bind(0) for _ in homes]
    ports = [sockets[0].getsockname()[1] for sockets in bound]
    # Before capsys starts: uvicorn binds its log handlers to the sys.stderr of the
    # moment, and pytest closes capsys's streams after each phase, which made every
    # later request log "ValueError: I/O operation on closed file".
    servers = [make_server(home, port, web) for home, port in zip(homes, ports, strict=True)]
    capsys: pytest.CaptureFixture[str] = request.getfixturevalue("capsys")
    threads = [
        threading.Thread(target=server.run, kwargs={"sockets": sockets}, daemon=True)
        for server, sockets in zip(servers, bound, strict=True)
    ]
    try:
        for thread in threads:
            thread.start()
        deadline = time.monotonic() + 10
        for server, thread in zip(servers, threads, strict=True):
            while not server.started:
                assert thread.is_alive() and time.monotonic() < deadline, "server did not start"
                time.sleep(0.05)
        yield [Cli(home.root, port, capsys) for home, port in zip(homes, ports, strict=True)]
    finally:
        for server in servers:
            server.should_exit = True
        for thread in threads:
            if thread.is_alive():
                thread.join(timeout=10)


@pytest.fixture
def served(tmp_path: Path, web: Path, request: pytest.FixtureRequest) -> Iterator[Cli]:
    home = Home(tmp_path / "h")
    home.init("n_luis_mac")
    with serving([home], web, request) as [cli]:
        yield cli


def seed(cli: Cli, team: str, type_: str, actor: dict[str, Any], data: dict[str, Any]) -> str:
    """An agent or system event the node signs with its key, as an agent or a CI
    evaluator would send it (`POST /api/t/{team}/agent/events`); returns its id.
    Seeds a `gate.evaluated` without running the scanner."""
    token = Home(cli.home).load().api_token
    response = httpx2.post(
        f"http://127.0.0.1:{cli.port}/api/t/{team}/agent/events",
        json={"type": type_, "actor": actor, "data": data},
        headers={"Authorization": f"Bearer {token}"},
        timeout=10,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def sign_on_page(page: Page, short: str) -> None:
    card = page.locator(f'[data-testid="draft"][data-short="{short}"]')
    card.get_by_role("button", name="Sign").click()
    result = page.locator(f'[data-testid="batch-result"][data-short="{short}"]')
    result.get_by_test_id("result-text").filter(
        has_text=f"Draft {short} signed and recorded."
    ).wait_for()
    card.wait_for(state="detached")


def sign_every_draft(page: Page) -> list[str]:
    """Sign each draft on the Sign page, one passkey prompt each, in an order the
    page allows (a draft waits for those it depends on); their types, in order."""
    cards = page.get_by_test_id("draft")
    expect(cards.first).to_be_visible()
    ready = cards.filter(has=page.get_by_role("button", name="Sign", exact=True, disabled=False))
    empty = page.get_by_test_id("empty")
    signed = []
    while True:
        # A signed draft leaves the page at once; the page reads the node's list
        # again, which may hold drafts the signature made (a new project's roles),
        # and says none are left only after that read.
        expect(ready.first.or_(empty)).to_be_visible()
        if empty.is_visible():
            break
        short, kind = (ready.first.get_attribute(f"data-{a}") for a in ("short", "type"))
        assert short is not None and kind is not None
        sign_on_page(page, short)
        signed.append(kind)
    return signed


class Device:
    """One browser context with one virtual authenticator (`internal`, or `usb`)."""

    def __init__(self, browser: Browser, transport: str = "internal") -> None:
        self.context = browser.new_context(locale="en-US")
        self.page = self.context.new_page()
        self.cdp = self.context.new_cdp_session(self.page)
        self.cdp.send("WebAuthn.enable", {"enableUI": False})
        self.authenticator = self.cdp.send(
            "WebAuthn.addVirtualAuthenticator",
            {
                "options": {
                    "protocol": "ctap2",
                    "ctap2Version": "ctap2_1",
                    "transport": transport,
                    "hasResidentKey": True,
                    "hasUserVerification": True,
                    "isUserVerified": True,
                    "automaticPresenceSimulation": True,
                }
            },
        )

    def credentials(self) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = self.cdp.send("WebAuthn.getCredentials", self.authenticator)[
            "credentials"
        ]
        return found
