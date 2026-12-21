"""A stand-in for the Claude Code CLI: `claude mcp add|remove --scope local`.

It replays the exit codes and messages recorded in
`fixtures/claude-code/mcp-cli.json` and keeps the local-scope servers of each
project in the JSON file named by `$FAKE_CLAUDE_STATE`, keyed by the working
directory, with every call appended to `calls`. Tests put a `claude` wrapper
around it first on `PATH`; the real CLI never runs in tests.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

RECORDED = Path(__file__).parent / "fixtures" / "claude-code" / "mcp-cli.json"


def reply(verb: str, ok: bool) -> tuple[int, str, str]:
    """The first recorded `claude mcp <verb>` that succeeded (ok) or failed."""
    for interaction in json.loads(RECORDED.read_text())["interactions"]:
        if interaction["argv"][1] == verb and (interaction["exit"] == 0) == ok:
            return interaction["exit"], interaction["stdout"], interaction["stderr"]
    raise LookupError(f"no recorded `claude mcp {verb}` with ok={ok}")


def main(argv: list[str]) -> int:
    state_path = Path(os.environ["FAKE_CLAUDE_STATE"])
    state: dict[str, Any] = (
        json.loads(state_path.read_text()) if state_path.exists() else {"calls": [], "projects": {}}
    )
    cwd = os.getcwd()
    state["calls"].append({"argv": argv, "cwd": cwd})
    servers = state["projects"].setdefault(cwd, {})
    code, stdout, stderr = 2, "", f"fake claude: unsupported arguments {argv}\n"
    if argv[:4] == ["mcp", "remove", "--scope", "local"] and len(argv) == 5:
        code, stdout, stderr = reply("remove", servers.pop(argv[4], None) is not None)
    elif argv[:4] == ["mcp", "add", "--scope", "local"] and argv[5:6] == ["--"] and argv[6:]:
        exists = argv[4] in servers
        if not exists:
            servers[argv[4]] = {"type": "stdio", "command": argv[6], "args": argv[7:], "env": {}}
        code, stdout, stderr = reply("add", not exists)
    state_path.write_text(json.dumps(state))
    sys.stdout.write(stdout)
    sys.stderr.write(stderr)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
