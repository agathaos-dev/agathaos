"""`agatha metrics`: dogfood metrics of a team, in Markdown or JSON (decision 0057).

Read-only. What the log shows comes from `agatha_core.metrics`, which reads the
projected State; this module adds what only the node has: the result of
`agatha verify`, how many hook failures `hooks.log` in the node home records
per day (never their text), and the cases a person or agent noted in a notes
file (`docs/dogfood/notes.md`): missing context, and manual steps someone took
so that work was recorded. Of a note it reads only the date, the kind and the
task references.
"""

from __future__ import annotations

import re
import time
from collections import Counter
from dataclasses import asdict, dataclass, fields
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from agatha_core.metrics import Counts, compute

from agatha_node.team import TeamNode
from agatha_node.verify import verify

DEFAULT_NOTES = Path("docs/dogfood/notes.md")
EPOCH = date(1970, 1, 1)
MISSING_CONTEXT, MANUAL_STEP = "missing-context", "manual-step"
_NOTE = re.compile(rf"^- (\d{{4}}-\d{{2}}-\d{{2}}) ({MISSING_CONTEXT}|{MANUAL_STEP})\b(.*)$")
_TASK_REF = re.compile(r"\btask:([0-9a-f]{8,64})\b")
_HOOK_FAILURE = re.compile(r"^(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}:\d{2} ")  # hooks.log_failure
_OFFSET = re.compile(r"^([+-])(\d{2}):(\d{2})$")


def parse_day(text: str) -> int:
    """Days since 1970-01-01 of a YYYY-MM-DD date."""
    try:
        return (date.fromisoformat(text) - EPOCH).days
    except ValueError:
        raise ValueError(f"{text!r} is not a date YYYY-MM-DD") from None


def iso_day(day: int) -> str:
    return (EPOCH + timedelta(days=day)).isoformat()


def parse_utc_offset(text: str) -> int:
    """Minutes east of UTC of `+HH:MM`, `-HH:MM` or `Z`."""
    if text == "Z":
        return 0
    match = _OFFSET.match(text)
    if match is None or int(match[2]) > 23 or int(match[3]) > 59:
        raise ValueError(f"{text!r} is not a UTC offset +HH:MM or -HH:MM")
    minutes = int(match[2]) * 60 + int(match[3])
    return -minutes if match[1] == "-" else minutes


def format_utc_offset(minutes: int) -> str:
    sign = "-" if minutes < 0 else "+"
    return f"{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def local_utc_offset() -> int:
    """This machine's UTC offset now, in minutes."""
    return time.localtime().tm_gmtoff // 60


@dataclass(frozen=True)
class Note:
    day: int
    kind: str  # missing-context or manual-step
    tasks: tuple[str, ...]  # hex prefixes of task ids


def read_notes(path: Path) -> list[Note]:
    """Entries `- YYYY-MM-DD <kind>[ task:<hex>]...: text`; other lines are ignored."""
    notes = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = _NOTE.match(line)
        if match is not None:
            tasks = tuple(_TASK_REF.findall(match[3]))
            notes.append(Note(parse_day(match[1]), match[2], tasks))
    return notes


def hook_failures(path: Path) -> Counter[int] | None:
    """Failures per day in a hooks.log (its local dates), or None without the file."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None
    days = (_HOOK_FAILURE.match(line) for line in text.splitlines())
    return Counter(parse_day(m[1]) for m in days if m is not None)


def _counts(counts: Counts) -> dict[str, Any]:
    doc = {}
    for f in fields(counts):
        value = getattr(counts, f.name)
        doc[f.name] = dict(sorted(value.items())) if isinstance(value, Counter) else value
    return doc


def report(
    node: TeamNode,
    *,
    first_day: int | None,
    last_day: int | None,
    utc_offset_minutes: int,
    notes: Path | None,
    hooks_log: Path,
) -> dict[str, Any]:
    """The metrics document that `agatha metrics --format json` prints."""
    m = compute(
        node.store.valid_events(),
        utc_offset_minutes=utc_offset_minutes,
        first_day=first_day,
        last_day=last_day,
    )
    checked = verify(node)
    failures = hook_failures(hooks_log)
    noted = read_notes(notes) if notes is not None else []
    manual_tasks = {t for n in noted if n.kind == MANUAL_STEP for t in n.tasks}

    def manual_step_noted(task_id: str) -> bool:
        return any(task_id.removeprefix("sha256:").startswith(p) for p in manual_tasks)

    noted_per_day = Counter((n.day, n.kind) for n in noted)
    days = [
        {
            "day": iso_day(day),
            **_counts(counts),
            "missing_context_noted": noted_per_day[day, MISSING_CONTEXT],
            "manual_steps_noted": noted_per_day[day, MANUAL_STEP],
            "hook_failures": (failures or Counter())[day],
        }
        for day, counts in sorted(m.days.items())
    ]
    tasks_done = [
        {
            "task": t.task,
            "title": t.title,
            "day": iso_day(t.day),
            "prs": list(t.prs),
            "commits": t.commits,
            "commits_with_trailer": t.commits_with_trailer,
            "manual_step_noted": manual_step_noted(t.task),
        }
        for t in m.tasks_done
    ]
    total = {
        **_counts(m.total),
        "sessions_open": len(m.open_sessions),
        "tasks_done_without_manual_step": sum(1 for t in tasks_done if not t["manual_step_noted"]),
        "missing_context_noted": sum(d["missing_context_noted"] for d in days),
        "manual_steps_noted": sum(d["manual_steps_noted"] for d in days),
        "hook_failures": sum(d["hook_failures"] for d in days),
    }
    return {
        "team": node.team,
        "window": {
            "from": None if first_day is None else iso_day(first_day),
            "to": None if last_day is None else iso_day(last_day),
            "utc_offset": format_utc_offset(utc_offset_minutes),
        },
        "log": {"events": m.events, "at": m.at},
        "verify": {
            "ok": checked.ok,
            "stored": checked.rows,
            "valid": checked.valid,
            "log_files": checked.log_files,
            "problems": checked.problems,
        },
        "hooks_log": {"exists": failures is not None, "failures": total["hook_failures"]},
        "notes": {
            "path": None if notes is None else str(notes),
            "missing_context": total["missing_context_noted"],
            "manual_steps": total["manual_steps_noted"],
        },
        "days": days,
        "total": total,
        "tasks_done": tasks_done,
        "decisions": [
            {
                "decision": o.id,
                "subject": o.label,
                "proposed": iso_day(o.day),
                "state": o.state,
                "minutes": o.minutes,
            }
            for o in m.decisions
        ],
        "signals": [
            {
                "signal": o.id,
                "reason": o.label,
                "raised": iso_day(o.day),
                "state": o.state,
                "minutes": o.minutes,
            }
            for o in m.signals
        ],
        "open_sessions": [
            {"session": s.session, "task": s.task, "tool": s.tool, "started": iso_day(s.day)}
            for s in m.open_sessions
        ],
        "prs_before_first_session": asdict(m.before_first_session),
        "open_prs": asdict(m.open_prs),
    }


# -- Markdown -------------------------------------------------------------------------


def _short(entity_id: str | None) -> str:
    return f"`{(entity_id or '').removeprefix('sha256:')[:8]}`"


def _cell(text: str, limit: int = 72) -> str:
    text = " ".join(text.split()).replace("|", "\\|")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _of(part: int, whole: int) -> str:
    share = f"{round(100 * part / whole)} %" if whole else "n/a"
    return f"{part} of {whole} ({share})"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _by_tool(counter: dict[str, int]) -> str:
    total = sum(counter.values())
    tools = ", ".join(f"{tool} {n}" for tool, n in counter.items())
    return f"{total} ({tools})" if tools else "0"


def _duration(minutes: int | None) -> str:
    if minutes is None:
        return "—"
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 24 * 60:
        return f"{minutes // 60} h {minutes % 60:02d} min"
    return f"{minutes // (24 * 60)} d {minutes % (24 * 60) // 60} h"


def _pr(ref: str) -> str:
    repo, _, number = ref.rpartition("#")
    return f"{repo.rsplit('/', 1)[-1]}#{number}"


def _table(head: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + " --- |" * len(head)]
    return lines + ["| " + " | ".join(row) + " |" for row in rows]


def markdown(doc: dict[str, Any]) -> str:
    window, total, checked = doc["window"], doc["total"], doc["verify"]
    days = doc["days"]
    first = window["from"] or (days[0]["day"] if days else "the start")
    last = window["to"] or (days[-1]["day"] if days else "the end")
    lines = [f"# Agatha metrics: {doc['team']}, {first} to {last}", ""]
    verified = "ok" if checked["ok"] else f"{len(checked['problems'])} problems"
    lines += [
        f"Days at UTC{window['utc_offset']}. Log: {doc['log']['events']} valid events, "
        f"up to {_short(doc['log']['at'])}. `agatha verify`: {verified} "
        f"({checked['stored']} stored events, {checked['valid']} valid, "
        f"{checked['log_files']} log files).",
        "",
    ]
    if checked["problems"]:
        lines += [*(f"- {p}" for p in checked["problems"]), ""]
    notes = doc["notes"]
    notes_line = f"`{notes['path']}`" if notes["path"] else "none"
    hooks = "" if doc["hooks_log"]["exists"] else " (no hooks.log)"
    lines += [
        f"Notes file: {notes_line}. Hook failures counted from the node's hooks.log{hooks}.",
        "",
    ]
    before, open_prs = doc["prs_before_first_session"], doc["open_prs"]
    lines += ["## Totals", ""]
    lines += _table(
        ["Metric", "Value"],
        [
            ["Sessions started", _by_tool(total["sessions_started"])],
            ["Sessions ended", _by_tool(total["sessions_ended"])],
            ["Sessions open at the end", str(total["sessions_open"])],
            [
                "Commits of merged PRs with `Agatha-Session`",
                _of(total["pr_commits_with_trailer"], total["pr_commits"]),
            ],
            [
                "Merge (squash) commits with `Agatha-Session`",
                _of(total["merge_commits_with_trailer"], total["merge_commits"]),
            ],
            ["Commits with the trailer never in a PR", str(total["commits_outside_prs"])],
            [
                "Commits with the trailer dropped from their PR (rebase, force-push)",
                str(total["commits_replaced_in_prs"]),
            ],
            [
                "Tasks done",
                f"{total['tasks_done']} ({total['tasks_done_without_manual_step']} without a "
                "manual step noted)",
            ],
            [
                "Decisions proposed / signed / rejected",
                f"{total['decisions_proposed']} / {total['decisions_signed']} / "
                f"{total['decisions_rejected']}",
            ],
            ["Signals raised / handled", f"{total['signals_raised']} / {total['signals_handled']}"],
            ["Missing context noted", str(total["missing_context_noted"])],
            ["Manual steps noted", str(total["manual_steps_noted"])],
            ["Hook failures", str(total["hook_failures"])],
            [
                "PRs first seen before any session (not above)",
                f"{_plural(before['prs'], 'PR')}, {_plural(before['commits'], 'commit')}",
            ],
            [
                "Open PRs at the end",
                f"{_plural(open_prs['prs'], 'PR')}, "
                f"{_of(open_prs['commits_with_trailer'], open_prs['commits'])} commits "
                "with the trailer",
            ],
        ],
    )
    lines += ["", "## Per day", ""]
    lines += _table(
        [
            "Day",
            "Sessions started",
            "Sessions ended",
            "PR commits with trailer",
            "Merge commits with trailer",
            "Trailer commits never in a PR / dropped from one",
            "Tasks done",
            "Decisions proposed / signed",
            "Signals raised / handled",
            "Missing context noted",
            "Manual steps noted",
            "Hook failures",
        ],
        [
            [
                d["day"],
                str(sum(d["sessions_started"].values())),
                str(sum(d["sessions_ended"].values())),
                f"{d['pr_commits_with_trailer']}/{d['pr_commits']}",
                f"{d['merge_commits_with_trailer']}/{d['merge_commits']}",
                f"{d['commits_outside_prs']} / {d['commits_replaced_in_prs']}",
                str(d["tasks_done"]),
                f"{d['decisions_proposed']} / {d['decisions_signed']}",
                f"{d['signals_raised']} / {d['signals_handled']}",
                str(d["missing_context_noted"]),
                str(d["manual_steps_noted"]),
                str(d["hook_failures"]),
            ]
            for d in days
        ],
    )
    lines += ["", "## Tasks done", ""]
    lines += _table(
        ["Task", "Title", "Done", "PRs", "PR commits with trailer", "Manual step noted"],
        [
            [
                _short(t["task"]),
                _cell(t["title"]),
                t["day"],
                ", ".join(map(_pr, t["prs"])),
                f"{t['commits_with_trailer']}/{t['commits']}",
                "yes" if t["manual_step_noted"] else "no",
            ]
            for t in doc["tasks_done"]
        ],
    )
    lines += ["", "## Decisions proposed", ""]
    lines += _table(
        ["Decision", "Subject", "Proposed", "State", "Time to signature or rejection"],
        [
            [
                _short(d["decision"]),
                _cell(d["subject"]),
                d["proposed"],
                d["state"],
                _duration(d["minutes"]),
            ]
            for d in doc["decisions"]
        ],
    )
    lines += ["", "## Signals raised", ""]
    lines += _table(
        ["Signal", "Reason", "Raised", "State", "Time to handle"],
        [
            [
                _short(s["signal"]),
                _cell(s["reason"]),
                s["raised"],
                s["state"],
                _duration(s["minutes"]),
            ]
            for s in doc["signals"]
        ],
    )
    lines += ["", "## Sessions open at the end", ""]
    lines += _table(
        ["Session", "Task", "Tool", "Started"],
        [
            [_short(s["session"]), _short(s["task"]), s["tool"], s["started"]]
            for s in doc["open_sessions"]
        ],
    )
    return "\n".join(lines) + "\n"
