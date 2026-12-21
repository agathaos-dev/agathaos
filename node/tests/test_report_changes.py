"""`agatha report changes`: a PR ingested from a recorded GitHub fixture, with its
reviews, merge time and the files of its merge commit (read from the local clone at
ingestion, then only from the log), in JSON, Markdown and PDF (phase 6 acceptance
criterion 3; decisions 0125 and 0126)."""

import io
import json
import shutil
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from agatha_node import ingest, report
from agatha_node.cli import main
from agatha_node.ingest import Ingestor, IngestReport
from agatha_node.repos import read_link
from nodekit import Cassette, Fleet, found_team, git
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "docs" / "specs" / "report.schema.json").read_text(encoding="utf-8"))
API = "github.com/acme/api"
DAY = ("--from", "2026-10-26", "--to", "2026-10-26", "--utc-offset=Z")


def run(capsys: pytest.CaptureFixture[str], home: Path, *argv: str) -> tuple[int, str, str]:
    code = main(["--home", str(home), *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


class Merged:
    """acme/api cloned and linked on Luis's node; PR #31 (one commit with the trailer,
    changing two files, squash-merged) ingested from `reviews_merged.json`. With
    `merge`, GitHub names that merge commit instead, which the clone does not have."""

    def __init__(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str], merge: str | None = None
    ) -> None:
        self.fleet: Fleet = found_team(tmp_path)
        self.home = self.fleet.homes["n_luis_mac"].root
        with self.fleet.node("n_luis_mac") as node:
            actor = node.emitter.agent_actor("claude-code")
            event, _ = node.emitter.emit(
                "session.started", actor, {"task": self.fleet.task, "trace_level": 2}
            )
        self.session = str(event["id"])
        clone = tmp_path / "src" / "api"
        clone.mkdir(parents=True)
        git(clone, "init", "-q", "--initial-branch=main")
        git(clone, "remote", "add", "origin", "git@github.com:acme/api.git")
        (clone / "README.md").write_text("api\n")
        git(clone, "add", "README.md")
        git(clone, "commit", "-q", "-m", "Initial commit")
        self.base = git(clone, "rev-parse", "HEAD")
        git(clone, "checkout", "-q", "-b", "retry")
        (clone / "app").mkdir()
        (clone / "app" / "charges.py").write_text("RETRIES = 3\n")
        (clone / "app" / "refunds.py").write_text("REFUNDS = True\n")
        git(clone, "add", "app")
        message = f"Retry failed charges\n\nAgatha-Session: {self.session}"
        git(clone, "commit", "-q", "-m", message)
        self.head = git(clone, "rev-parse", "HEAD")
        git(clone, "checkout", "-q", "main")
        git(clone, "merge", "-q", "--squash", "retry")
        git(clone, "commit", "-q", "-m", "Retry failed charges (#31)")
        self.merge = merge or git(clone, "rev-parse", "HEAD")
        self.clone = clone
        assert main(["--home", str(self.home), "repo", "link", "--path", str(clone)]) == 0
        capsys.readouterr()
        values = {"head": self.head, "merge": self.merge, "base": self.base}
        cassette = Cassette("reviews_merged.json", {**values, "session": self.session})
        with self.fleet.node("n_luis_mac") as node:
            self.report = IngestReport()
            Ingestor(node, cassette.client).github_repo(read_link(clone), self.report, clone)
            node.refresh()
            (self.merged,) = [
                e["data"] for e in node.store.valid_events() if e["data"].get("kind") == "pr_merged"
            ]
        emitted = {"commit": 1, "pr_opened": 1, "review": 3, "pr_merged": 1}
        assert self.report.emitted == emitted


@pytest.fixture
def merged(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Merged:
    return Merged(tmp_path, capsys)


def test_the_merge_records_its_files_and_the_report_reads_only_the_log(
    merged: Merged, capsys: pytest.CaptureFixture[str]
) -> None:
    assert merged.merged["changed_files"] == 2
    files = [a for a in merged.merged["anchors"] if a["kind"] == "file"]
    assert files == [
        {"kind": "file", "repo": API, "path": path, "commit": merged.merge}
        for path in ("app/charges.py", "app/refunds.py")
    ]
    shutil.rmtree(merged.clone)  # the report never reads a clone
    (change,) = report_json(capsys, merged)["changes"]
    assert change["files"] == ["app/charges.py", "app/refunds.py"]


def test_a_merge_with_more_files_than_the_bound_records_the_first_ones(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ingest, "MAX_FILE_ANCHORS", 1)
    merged = Merged(tmp_path, capsys)
    assert merged.merged["changed_files"] == 2
    assert [a["path"] for a in merged.merged["anchors"] if a["kind"] == "file"] == [
        "app/charges.py"
    ]
    (change,) = report_json(capsys, merged)["changes"]
    assert (change["files"], change["files_state"]) == (["app/charges.py"], "truncated")
    code, out, _ = run(capsys, merged.home, "report", "changes", *DAY)
    assert "| Files | 2, the first 1 recorded: app/charges.py |" in out


def test_a_merge_commit_not_in_the_clone_leaves_the_files_not_recorded(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    merged = Merged(tmp_path, capsys, merge="ab" * 20)
    assert "changed_files" not in merged.merged
    assert not [a for a in merged.merged["anchors"] if a["kind"] == "file"]
    assert merged.report.files_unknown == [f"{API}#31"]
    assert "1 merges without their files (merge commit not in the clone)" in (
        merged.report.describe()
    )
    (change,) = report_json(capsys, merged)["changes"]
    assert (change["files"], change["files_state"]) == (None, "not_recorded")
    assert report_json(capsys, merged)["summary"]["facts"]["with_files_recorded"] == 0


def test_file_anchors_skip_paths_that_are_not_canonical_text() -> None:
    nfd = "cafe\u0301.py".encode()
    paths = [b"b.py", b"a.py", nfd, b"\xff.py", b"a.py"]
    assert [a["path"] for a in ingest.file_anchors(API, "c" * 40, paths)] == ["a.py", "b.py"]


def report_json(capsys: pytest.CaptureFixture[str], merged: Merged, *argv: str) -> Any:
    code, out, err = run(capsys, merged.home, "report", "changes", *DAY, "--format", "json", *argv)
    assert code == 0, err
    return json.loads(out)


def test_json_lists_the_merge_its_reviews_files_task_and_approvals(
    merged: Merged, capsys: pytest.CaptureFixture[str]
) -> None:
    doc = report_json(capsys, merged)
    jsonschema.Draft202012Validator(SCHEMA).validate(doc)
    (change,) = doc["changes"]
    assert change["pr"]["number"] == 31
    assert (change["pr"]["merged_at"], change["pr"]["merged_at_source"]) == (
        "2026-10-26T10:04:00Z",
        "forge",
    )
    assert change["commits"] == [
        {"sha": merged.head, "merge": False, "sessions": [merged.session]},
        {"sha": merged.merge, "merge": True, "sessions": []},
    ]
    assert change["files"] == ["app/charges.py", "app/refunds.py"]
    assert (change["files_state"], change["changed_files"]) == ("recorded", 2)
    assert [t["task"] for t in change["tasks"]] == [merged.fleet.task]
    assert change["tools"] == ["claude-code"] and change["people"] == ["p_luis"]
    reviews = [(e["result"], e.get("reviewer")) for e in change["evidence"]]
    # the pending review (no submitted_at) is not evidence; a deleted account has no login
    assert reviews == [("changes_requested", "lu-dev"), ("commented", None), ("approved", "lu-dev")]
    assert {(a["how"], a.get("reviewer") or a.get("person")) for a in change["approvals"]} == {
        ("review", "lu-dev"),
        ("task.created", "p_luis"),
    }
    assert doc["summary"]["facts"]["approvers"] == ["forge:lu-dev", "p_luis"]


def test_the_same_log_gives_the_same_bytes_and_repos_filter(
    merged: Merged, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ("report", "changes", *DAY, "--format", "json")
    first, second = run(capsys, merged.home, *args), run(capsys, merged.home, *args)
    assert first == second
    web = report_json(capsys, merged, "--repo", "github.com/acme/web")
    assert (web["repos"], web["changes"]) == (["github.com/acme/web"], [])
    before = run(
        capsys,
        merged.home,
        "report",
        "changes",
        "--from",
        "2026-10-25",
        "--to",
        "2026-10-25",
        "--utc-offset=Z",
        "--format",
        "json",
    )
    assert json.loads(before[1])["changes"] == []


def test_markdown_has_the_summary_and_one_section_per_change(
    merged: Merged, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(capsys, merged.home, "report", "changes", *DAY)
    assert code == 0
    assert out.startswith("# Change-management report: ")
    for heading in ("## Summary", "## Changes", f"### {API}#31: "):
        assert heading in out
    assert "**Who approves changes?**" in out
    assert "| Files | 2: app/charges.py, app/refunds.py |" in out
    assert "forge:lu-dev approved the review" in out


def test_pdf_renders_with_the_expected_sections(
    merged: Merged, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "report.pdf"
    code, _, err = run(
        capsys, merged.home, "report", "changes", *DAY, "--format", "pdf", "--output", str(path)
    )
    assert code == 0 and "1 changes" in err
    data = path.read_bytes()
    assert data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF")
    reader = PdfReader(io.BytesIO(data))
    outline = reader.outline
    assert [item.title for item in outline if not isinstance(item, list)] == [
        "Summary",
        "Changes",
    ]
    changes = outline[-1]
    assert isinstance(changes, list)  # the sections below "Changes", one per change
    assert [str(item.title) for item in changes if not isinstance(item, list)] == [
        f"{API}#31: Task"
    ]
    text = "\n".join(page.extract_text() for page in reader.pages)
    for expected in ("How are changes reviewed?", "Where is evidence kept?", "app/charges.py"):
        assert expected in text
    again = tmp_path / "again.pdf"
    run(capsys, merged.home, "report", "changes", *DAY, "--format", "pdf", "-o", str(again))
    assert again.read_bytes() == data


def test_bad_arguments_exit_2(merged: Merged, capsys: pytest.CaptureFixture[str]) -> None:
    home = merged.home
    late = ("--from", "2026-10-27", "--to", "2026-10-26")
    assert run(capsys, home, "report", "changes", *late)[0] == 2
    assert run(capsys, home, "report", "changes", *DAY, "--repo", "GitHub.com/Acme/API")[0] == 2
    bad_day = ("--from", "2026-13-01", "--to", "2026-10-26")
    assert run(capsys, home, "report", "changes", *bad_day)[0] == 2


def test_pdf_breaks_a_change_with_many_files_across_pages() -> None:
    golden = ROOT / "core" / "tests" / "fixtures" / "report_changes.json"
    doc = json.loads(golden.read_text(encoding="utf-8"))
    paths = [f"src/module_{n:04d}/handlers/very_long_file_name_{n}.py" for n in range(900)]
    doc["changes"][0]["files"] = paths
    doc["changes"][0]["changed_files"] = len(paths)
    doc["changes"][0]["pr"]["repo"] = "github.com/acme/api — ünïcode → ok"
    reader = PdfReader(io.BytesIO(report.pdf(doc)))
    assert len(reader.pages) > 3
    text = "\n".join(page.extract_text() for page in reader.pages)
    assert "very_long_file_name_899.py" in text and "ünïcode ? ok" in text
