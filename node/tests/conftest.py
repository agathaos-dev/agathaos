from collections.abc import Iterator
from pathlib import Path

import pytest

# Browser end-to-end fixtures (`web`, `playwright`, `served`), shared by the e2e tests.
from e2ekit import playwright, served, web  # noqa: F401


@pytest.fixture(autouse=True)
def isolated_git_and_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Node tests never read the developer's git config, ~/.agatha or ~/.claude.json."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    # git's default excludes file is $XDG_CONFIG_HOME/git/ignore (else ~/.config/git/ignore).
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("AGATHA_HOME", str(tmp_path / "default-home"))
    # Should a real `claude` ever run, it writes here (tests use node/tests/fake_claude.py).
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-config"))
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    # Run from a Claude Code session, the tests would inherit its agent identity.
    for name in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_PID", "AGATHA_SESSION", "AGATHA_PROJECT"):
        monkeypatch.delenv(name, raising=False)
    # Commands resolve the project from the working directory's repository (spec 08):
    # never from the checkout the tests run in.
    monkeypatch.chdir(tmp_path)
    yield
