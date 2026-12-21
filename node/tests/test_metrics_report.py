"""`agatha metrics`: dogfood metrics of a test team, its hooks.log and a notes file."""

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from agatha_core.metrics import DAY_MS, day_of
from agatha_core.validate import Status
from agatha_node import metrics
from agatha_node.cli import main
from agatha_node.team import TeamNode
from nodekit import REPOS, T0, Fleet, found_team

REPO = REPOS[0]
HOUR = 3_600_000
SECRET = "ghp_" + "x" * 36  # must never leave hooks.log or the notes


def run(capsys: pytest.CaptureFixture[str], home: Path, *argv: str) -> tuple[int, str, str]:
    code = main(["--home", str(home), *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def commit(sha: str) -> dict[str, str]:
    return {"kind": "commit", "repo": REPO, "sha": sha}


def two_days(tmp_path: Path) -> tuple[Fleet, Path, str]:
    """Founding on 2026-10-21 (UTC-03:00), a session that day, its PR merged the next.

    Returns the fleet, n_luis_mac's home and the session id.
    """
    fleet = found_team(tmp_path)
    home = fleet.homes["n_luis_mac"].root
    now = [T0 + 2 * HOUR]  # 2026-10-21 07:00 at UTC-03:00
    with TeamNode(fleet.homes["n_luis_mac"], fleet.team.team, now_ms=lambda: now[0]) as node:
        emitter = node.emitter
        agent, git = emitter.agent_actor("claude-code"), emitter.system_actor("git")

        def emit(type_: str, actor: dict[str, Any], data: dict[str, Any]) -> str:
            event, result = emitter.emit(type_, actor, data)
            assert result.status is Status.VALID, (type_, result)
            return str(event["id"])

        session = emit("session.started", agent, {"task": fleet.task, "trace_level": 2})
        emit(
            "delivery.observed",
            git,
            {
                "kind": "commit",
                "repo": REPO,
                "ref": "a1",
                "anchors": [commit("a1")],
                "session": session,
            },
        )
        now[0] += DAY_MS
        merged = [
            {"kind": "pr", "repo": REPO, "number": 7},
            commit("a1"),
            commit("a2"),
            commit("m7"),
        ]
        emit(
            "delivery.observed",
            emitter.system_actor("github"),
            {"kind": "pr_merged", "repo": REPO, "ref": 7, "anchors": merged, "merge_commit": "m7"},
        )
        emit("signal.raised", agent, {"severity": 2, "reason": "Spec is silent", "anchors": []})
        emit("session.ended", agent, {"session": session})
        node.refresh()
    return fleet, home, session


def write_hooks_log(home: Path) -> None:
    (home / "hooks.log").write_text(
        "2026-10-22T09:15:00 claude-code PostToolUse\n"
        "Traceback (most recent call last):\n"
        f'  File "x.py", line 1, in <module>\nValueError: token {SECRET}\n\n'
        "2026-10-22T23:59:59 git prepare-commit-msg\nTraceback (most recent call last):\n\n"
        "2026-10-25T08:00:00 claude-code Stop\nTraceback (most recent call last):\n\n",
        encoding="utf-8",
    )


def write_notes(path: Path, task: str) -> None:
    prefix = task.removeprefix("sha256:")[:8]
    path.write_text(
        "# Dogfood notes\n\n"
        "    - YYYY-MM-DD missing-context: example in the format section, not an entry\n\n"
        "## Entries\n\n"
        f"- 2026-10-21 missing-context: the agent did not know where {SECRET} lives\n"
        f"- 2026-10-22 manual-step task:{prefix}: trailer added with AGATHA_SESSION\n"
        "- 2026-10-22 observation: not counted\n"
        "- 2026-10-30 missing-context: after the window\n",
        encoding="utf-8",
    )


WINDOW = ("--from", "2026-10-21", "--to", "2026-10-22", "--utc-offset=-03:00")


def test_json_counts_per_day_and_in_total(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fleet, home, _ = two_days(tmp_path)
    write_hooks_log(home)
    notes = tmp_path / "notes.md"
    write_notes(notes, fleet.task)
    code, stdout, _ = run(
        capsys, home, "metrics", *WINDOW, "--notes", str(notes), "--format", "json"
    )
    assert code == 0
    doc = json.loads(stdout)
    assert doc["team"] == fleet.team.team
    assert doc["window"] == {"from": "2026-10-21", "to": "2026-10-22", "utc_offset": "-03:00"}
    days = {d["day"]: d for d in doc["days"]}
    assert list(days) == ["2026-10-21", "2026-10-22"]
    first, second = days["2026-10-21"], days["2026-10-22"]
    assert first["sessions_started"] == {"claude-code": 1}
    assert first["missing_context_noted"] == 1
    assert (second["pr_commits"], second["pr_commits_with_trailer"]) == (2, 1)
    assert (second["merge_commits"], second["merge_commits_with_trailer"]) == (1, 0)
    assert (second["tasks_done"], second["signals_raised"]) == (1, 1)
    assert (second["hook_failures"], second["manual_steps_noted"]) == (2, 1)
    total = doc["total"]
    assert total["sessions_ended"] == {"claude-code": 1}
    assert total["tasks_done"] == 1
    assert total["tasks_done_without_manual_step"] == 0
    assert (total["hook_failures"], total["missing_context_noted"]) == (2, 1)
    assert total["sessions_open"] == 0
    (task,) = doc["tasks_done"]
    assert (task["task"], task["day"], task["prs"]) == (fleet.task, "2026-10-22", [f"{REPO}#7"])
    assert (task["commits"], task["commits_with_trailer"], task["manual_step_noted"]) == (
        2,
        1,
        True,
    )
    (signal,) = doc["signals"]
    assert (signal["reason"], signal["state"], signal["minutes"]) == (
        "Spec is silent",
        "raised",
        None,
    )
    assert doc["verify"]["ok"] is True
    assert doc["hooks_log"] == {"exists": True, "failures": 2}
    assert doc["notes"] == {"path": str(notes), "missing_context": 1, "manual_steps": 1}
    assert doc["prs_before_first_session"] == {"prs": 0, "commits": 0, "commits_with_trailer": 0}
    assert SECRET not in stdout


def test_markdown_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fleet, home, _ = two_days(tmp_path)
    write_hooks_log(home)
    notes = tmp_path / "notes.md"
    write_notes(notes, fleet.task)
    code, stdout, _ = run(capsys, home, "metrics", *WINDOW, "--notes", str(notes))
    assert code == 0
    assert stdout.startswith(f"# Agatha metrics: {fleet.team.team}, 2026-10-21 to 2026-10-22")
    assert "| Commits of merged PRs with `Agatha-Session` | 1 of 2 (50 %) |" in stdout
    assert "| Merge (squash) commits with `Agatha-Session` | 0 of 1 (0 %) |" in stdout
    assert "| Tasks done | 1 (0 without a manual step noted) |" in stdout
    assert "| 2026-10-22 | 0 | 1 | 1/2 | 0/1 | 0 / 0 | 1 | 0 / 0 | 1 / 0 | 0 | 1 | 2 |" in stdout
    assert "| Open PRs at the end | 0 PRs, 0 of 0 (n/a) commits with the trailer |" in stdout
    assert "`agatha verify`: ok" in stdout
    assert SECRET not in stdout


def test_defaults_without_a_notes_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, home, session = two_days(tmp_path)
    monkeypatch.chdir(tmp_path)  # no docs/dogfood/notes.md here
    code, stdout, _ = run(
        capsys, home, "metrics", "--utc-offset=+00:00", "--format", "json", "--to", "2026-10-21"
    )
    assert code == 0
    doc = json.loads(stdout)
    assert doc["notes"] == {"path": None, "missing_context": 0, "manual_steps": 0}
    assert doc["hooks_log"] == {"exists": False, "failures": 0}
    assert doc["window"]["from"] is None
    assert [d["day"] for d in doc["days"]] == ["2026-10-21"]
    assert [s["session"] for s in doc["open_sessions"]] == [session]


def test_notes_in_the_default_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    fleet, home, _ = two_days(tmp_path)
    notes = tmp_path / "docs" / "dogfood" / "notes.md"
    notes.parent.mkdir(parents=True)
    write_notes(notes, fleet.task)
    monkeypatch.chdir(tmp_path)
    code, stdout, _ = run(capsys, home, "metrics", *WINDOW, "--format", "json")
    assert code == 0
    assert json.loads(stdout)["notes"]["path"] == "docs/dogfood/notes.md"


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (("--from", "2026-10-23", "--to", "2026-10-22"), "after"),
        (("--from", "22/10/2026"), "YYYY-MM-DD"),
        (("--utc-offset=-3",), "+HH:MM"),
        (("--notes", "missing.md"), "missing.md"),
    ],
)
def test_usage_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], argv: tuple[str, ...], message: str
) -> None:
    _, home, _ = two_days(tmp_path)
    code, _, stderr = run(capsys, home, "metrics", *argv)
    assert code == 2
    assert message in stderr


def test_read_notes_and_hook_failures(tmp_path: Path) -> None:
    notes = tmp_path / "notes.md"
    write_notes(notes, "sha256:" + "ab" * 32)
    found = metrics.read_notes(notes)
    assert [(metrics.iso_day(n.day), n.kind, n.tasks) for n in found] == [
        ("2026-10-21", "missing-context", ()),
        ("2026-10-22", "manual-step", ("abababab",)),
        ("2026-10-30", "missing-context", ()),
    ]
    write_hooks_log(tmp_path)
    failures = metrics.hook_failures(tmp_path / "hooks.log")
    assert failures == Counter(
        {metrics.parse_day("2026-10-22"): 2, metrics.parse_day("2026-10-25"): 1}
    )
    assert metrics.hook_failures(tmp_path / "none.log") is None


def test_days_and_offsets_round_trip() -> None:
    assert metrics.iso_day(day_of(T0, 0)) == "2026-10-21"
    assert metrics.parse_day("2026-10-21") == day_of(T0, 0)
    assert metrics.parse_utc_offset("-03:00") == -180
    assert metrics.parse_utc_offset("+05:30") == 330
    assert metrics.parse_utc_offset("Z") == 0
    assert metrics.format_utc_offset(-180) == "-03:00"
    assert metrics.format_utc_offset(0) == "+00:00"
