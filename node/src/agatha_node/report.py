"""`agatha report changes`: the change-management report in Markdown, JSON or PDF.

Read-only (decision 0125). The document comes from `agatha_core.report`, which reads
the log alone: a merge's files are those its `pr_merged` recorded at ingestion, and no
clone is read here. Markdown and PDF render that document and add nothing to it; the
PDF uses fpdf2 with its core fonts (decision 0126), so characters outside Windows-1252
print as `?` there, never in the JSON or the Markdown.
"""

from __future__ import annotations

import datetime
from collections.abc import Collection, Mapping
from typing import Any

from agatha_core import report as core_report
from agatha_core.report import Window

from agatha_node.team import TeamNode

PDF_ENCODING = "windows-1252"


def changes(node: TeamNode, window: Window, repos: Collection[str] | None) -> dict[str, Any]:
    """The document that `agatha report changes --format json` prints."""
    return core_report.changes(node.store.valid_events(), window=window, repos=repos)


# -- Markdown -------------------------------------------------------------------------


def _short(entity_id: str | None) -> str:
    return (entity_id or "").removeprefix("sha256:")[:8]


def _cell(value: Any, limit: int = 80) -> str:
    text = " ".join(str(value).split()).replace("|", "\\|")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _actor(actor: Mapping[str, Any]) -> str:
    if actor["kind"] == "agent":
        return f"{actor['tool']} for {actor['person']}"
    if actor["kind"] == "person":
        return str(actor["person"])
    return f"system ({actor.get('source', '?')})"


def _approval(approval: Mapping[str, Any]) -> str:
    how = approval["how"]
    if how == "review":
        who = approval.get("person") or f"forge:{approval.get('reviewer', '?')}"
        return f"{who} approved the review"
    if how == "task.created":
        return f"{approval['person']} created task {_short(approval['task'])}"
    return f"{approval['person']} signed decision {_short(approval['decision'])}"


def _evidence(item: Mapping[str, Any]) -> str:
    detail = item.get("workflow") or item.get("source") or item.get("reviewer") or ""
    on = ", ".join(sha[:10] for sha in item["commits"]) or "the task"
    label = f"{item['kind']} {detail}".strip()
    return f"{label}: {item['result']} (on {on}, {item['recorded']})"


def _gate(gate: Mapping[str, Any]) -> str:
    target = str(gate["target"])
    target = target if target.startswith("pr:") else "task " + _short(target)
    return (
        f"{gate['point'] or 'gate'} gate {_short(gate['gate'])} on {target}: {gate['result']} "
        f"at {gate['commit'][:10]}, {gate['violations']} violations, signed by {gate['evaluator']}"
    )


def _decision(decision: Mapping[str, Any]) -> str:
    chosen = f": {decision['alternative']}" if decision["alternative"] else ""
    signed = ", ".join(decision["signed_by"])
    return (
        f"{_short(decision['decision'])} {decision['subject']}{chosen} (signed by {signed} on "
        f"{decision['signed'][:10]}, {decision['state']} now; {', '.join(decision['why'])})"
    )


def _change_lines(change: Mapping[str, Any]) -> list[tuple[str, str]]:
    """(label, text) rows of one change, the same in Markdown and PDF."""
    pr = change["pr"]
    merged = pr["merged_at"] + ("" if pr["merged_at_source"] == "forge" else " (observed)")
    commits = [
        f"{c['sha'][:10]}{' (merge)' if c['merge'] else ''}"
        + (f", session {', '.join(_short(s) for s in c['sessions'])}" if c["sessions"] else "")
        for c in change["commits"]
    ]
    if change["files_state"] == "recorded":
        files = f"{change['changed_files']}: " + ", ".join(change["files"])
    elif change["files_state"] == "truncated":
        files = (
            f"{change['changed_files']}, the first {len(change['files'])} recorded: "
            + ", ".join(change["files"])
        )
    else:
        files = "not recorded (the merge was ingested without its merge commit's files)"
    tasks = [
        f"{_short(t['task'])} {t['title']} ({t['state']}), initiative {t['initiative']['title']}"
        + (f", proposed by {_actor(t['proposed_by'])}" if "proposed_by" in t else "")
        for t in change["tasks"]
    ]
    sessions = [
        f"{_short(s['session'])} {_actor(s['actor'])}, {s['started']} "
        + (f"to {s['ended']}" if "ended" in s else "and still open")
        for s in change["sessions"]
    ]
    rows = [
        ("Merged", merged + (f", merge commit {pr['merge_commit']}" if pr["merge_commit"] else "")),
        ("Commits", "; ".join(commits) or "none recorded"),
        ("Files", files),
        ("Tasks", "; ".join(tasks) or "none: a change without a task"),
        ("Agent tools", ", ".join(change["tools"]) or "none"),
        ("People", ", ".join(change["people"]) or "none"),
        ("Sessions", "; ".join(sessions) or "none"),
        ("Evidence", "; ".join(map(_evidence, change["evidence"])) or "none"),
        ("Gates", "; ".join(map(_gate, change["gates"])) or "none evaluated"),
        ("Decisions", "; ".join(map(_decision, change["decisions"])) or "none in force"),
        ("Approvals", "; ".join(map(_approval, change["approvals"])) or "none"),
    ]
    return rows


def _title(doc: Mapping[str, Any]) -> str:
    team = doc["team"]["name"] if doc["team"] else "no team"
    window = doc["window"]
    return f"Change-management report: {team}, {window['from']} to {window['to']}"


def intro(doc: Mapping[str, Any]) -> str:
    window, log = doc["window"], doc["log"]
    repos = ", ".join(doc["repos"]) if doc["repos"] else "all repositories"
    return (
        f"Pull requests merged from {window['from']} to {window['to']} (days at "
        f"UTC{window['utc_offset']}) in {repos}. Computed from the team's Agatha log: "
        f"{log['events']} events up to {_short(log['at']) or 'the start'}, "
        f"{log['invalid_by_authority']} flagged invalid by authority."
    )


def _facts(doc: Mapping[str, Any]) -> list[tuple[str, str]]:
    f = doc["summary"]["facts"]
    n = f["changes"]
    tools = ", ".join(f"{t} {c}" for t, c in f["agent_tools"].items()) or "none"
    return [
        ("Changes merged", str(n)),
        ("Belonging to a task", f"{f['with_task']} of {n}"),
        ("Changes without a task", f"{f['without_task']} of {n}"),
        ("With an agent session", f"{f['with_agent_session']} of {n} ({tools})"),
        ("Commits naming their session", f"{f['commits_with_session']} of {f['commits']}"),
        ("Approved by a person in Agatha", f"{f['with_person_approval']} of {n}"),
        ("Approved by a review on the forge", f"{f['with_forge_approval']} of {n}"),
        ("Without approval", f"{f['without_approval']} of {n}"),
        ("Successful CI", f"{f['with_ci_success']} of {n}"),
        ("Failed CI only", f"{f['with_ci_failure_only']} of {n}"),
        ("Tests / analysis recorded", f"{f['with_tests']} / {f['with_analysis']} of {n}"),
        (
            "Gates passed / failed / none",
            f"{f['gates_passed']} / {f['gates_failed']} / {f['without_gate']}",
        ),
        ("Decisions in force", str(f["decisions"])),
        ("Approvers", ", ".join(f["approvers"]) or "none"),
        ("Merge time from the forge", f"{f['merge_time_from_forge']} of {n}"),
    ]


def _change_title(change: Mapping[str, Any]) -> str:
    pr = change["pr"]
    titles = ", ".join(t["title"] for t in change["tasks"]) or "change without a task"
    return f"{pr['repo']}#{pr['number']}: {titles}"


def markdown_body(doc: Mapping[str, Any], level: int = 2) -> list[str]:
    """The report's summary and changes, their headings at Markdown `level`."""
    h = "#" * level
    lines = [f"{h} Summary", ""]
    for answer in doc["summary"]["answers"]:
        lines += [f"**{answer['question']}** {answer['answer']}", ""]
    lines += ["| Fact | Value |", "| --- | --- |"]
    lines += [f"| {label} | {_cell(value, 200)} |" for label, value in _facts(doc)]
    lines += ["", f"{h} Changes", ""]
    if not doc["changes"]:
        lines += ["No pull request merged in this period.", ""]
    for change in doc["changes"]:
        lines += [f"{h}# {_change_title(change)}", "", "| | |", "| --- | --- |"]
        lines += [f"| {label} | {_cell(text, 2000)} |" for label, text in _change_lines(change)]
        lines.append("")
    return lines


def markdown(doc: Mapping[str, Any]) -> str:
    lines = [f"# {_title(doc)}", "", intro(doc), ""]
    return "\n".join(lines + markdown_body(doc))


# -- PDF --------------------------------------------------------------------------------


def _pdf_text(text: str) -> str:
    """Text the core fonts can print: Windows-1252, other characters as `?`."""
    return text.encode(PDF_ENCODING, "replace").decode(PDF_ENCODING)


class Pdf:
    """An A4 document in fpdf2's core fonts: headings with outlines, paragraphs, short
    rows and long labelled fields. `agatha baseline` writes with it too."""

    def __init__(self, title: str, creator: str, created: str) -> None:
        from fpdf import FPDF  # imported here: only PDF output needs it

        self.out = out = FPDF(format="A4")
        out.core_fonts_encoding = PDF_ENCODING
        out.set_auto_page_break(auto=True, margin=15)
        year, month, day = map(int, created.split("-"))
        out.set_creation_date(datetime.datetime(year, month, day, tzinfo=datetime.UTC))
        out.set_title(_pdf_text(title))
        out.set_creator(creator)
        out.add_page()
        out.set_font("Helvetica", "B", 15)
        out.multi_cell(0, 7, _pdf_text(title), align="L", new_x="LMARGIN", new_y="NEXT")
        out.ln(1)

    def heading(self, text: str, level: int, size: int) -> None:
        out = self.out
        out.set_font("Helvetica", "B", size)
        out.start_section(_pdf_text(text), level=level)
        out.multi_cell(0, size * 0.5, _pdf_text(text), align="L", new_x="LMARGIN", new_y="NEXT")
        out.ln(1)

    def paragraph(self, text: str, style: str = "") -> None:
        out = self.out
        out.set_font("Helvetica", style, 9)
        out.multi_cell(0, 4.5, _pdf_text(text), align="L", new_x="LMARGIN", new_y="NEXT")
        out.ln(1.5)

    def rows(self, items: list[tuple[str, str]]) -> None:
        """Short facts as a table: a table row must fit on one page."""
        out = self.out
        out.set_font("Helvetica", "", 8)
        with out.table(col_widths=(28, 92), text_align="LEFT", first_row_as_headings=False) as t:
            for label, text in items:
                row = t.row()
                row.cell(_pdf_text(label))
                row.cell(_pdf_text(text))
        out.ln(3)

    def fields(self, items: list[tuple[str, str]]) -> None:
        """Labelled paragraphs, which break across pages: a change may touch hundreds
        of files."""
        out = self.out
        for label, text in items:
            out.set_font("Helvetica", "B", 8)
            out.cell(28, 4, _pdf_text(label))
            out.set_font("Helvetica", "", 8)
            out.multi_cell(0, 4, _pdf_text(text), align="L", new_x="LMARGIN", new_y="NEXT")
            out.ln(0.8)
        out.ln(2)

    def bytes(self) -> bytes:
        return bytes(self.out.output())


def pdf_body(w: Pdf, doc: Mapping[str, Any], level: int = 0) -> None:
    """The report's summary and changes, their headings at outline `level`."""
    w.heading("Summary", level, 13 - level)
    for answer in doc["summary"]["answers"]:
        w.paragraph(answer["question"], "B")
        w.paragraph(answer["answer"])
    w.rows(_facts(doc))
    w.heading("Changes", level, 13 - level)
    if not doc["changes"]:
        w.paragraph("No pull request merged in this period.")
    for change in doc["changes"]:
        w.heading(_change_title(change), level + 1, 10)
        w.fields(_change_lines(change))


def pdf(doc: Mapping[str, Any]) -> bytes:
    """The report as a PDF: the summary, then one section per change, with outlines.

    Its creation date is the end of the window, so the same document gives the same
    bytes."""
    w = Pdf(_title(doc), "agatha report changes", doc["window"]["to"])
    w.paragraph(intro(doc))
    pdf_body(w, doc)
    return w.bytes()
