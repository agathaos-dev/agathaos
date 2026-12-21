"""`agatha verify`: rebuild everything from the log and compare with what is stored.

Checks, in order:

1. every file of the log clone is named after its event id and is stored;
2. a fresh store fed with every stored row, in arrival order, gives each row
   the same status (valid, pending, invalid) as the node's store;
3. the projection of the rebuilt valid events equals, byte for byte, the
   projection stored in the projection tables.

Invalid events are listed after the checks: they are kept, never applied, and
not a problem (SPEC section 8).

With `repair`, the stored invalid events are first checked again with this
node's rules (docs/decisions/0204), then a projection mismatch is fixed by
writing the rebuilt state (the log is never touched).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from agatha_core.ids import event_path
from agatha_core.projection import project
from agatha_core.sqldb import has_tables, read_tables, write_tables
from agatha_core.store import SQLiteEventStore

from agatha_node.sync import file_id
from agatha_node.team import TeamNode, invalid_rows


@dataclass
class VerifyReport:
    rows: int = 0
    valid: int = 0
    log_files: int = 0
    problems: list[str] = field(default_factory=list)
    repaired: bool = False
    rechecked: int = 0
    invalid: list[dict[str, Any]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def describe(self) -> str:
        head = f"{self.rows} stored events ({self.valid} valid), {self.log_files} log files: " + (
            "ok" if self.ok else f"{len(self.problems)} problems"
        )
        lines = [head, *(f"- {p}" for p in self.problems)]
        if self.rechecked:
            count = self.rechecked
            lines.append(f"{count} event{'s' if count > 1 else ''} changed status on a new check")
        if self.repaired:
            lines.append("projection tables rewritten from the log")
        if self.invalid:
            count = len(self.invalid)
            lines.append(
                f"{count} invalid event{'s' if count > 1 else ''}, stored and never applied:"
            )
            lines += [
                f"  seq {e['seq']} {e['id']} {e['type']}: {e['reason']} ({e['detail']})"
                for e in self.invalid
            ]
        return "\n".join(lines)


def verify(node: TeamNode, repair: bool = False) -> VerifyReport:
    report = VerifyReport()
    store = node.store
    if repair:
        report.rechecked = len(node.recheck_invalid())

    for rel in node.log.event_files():
        report.log_files += 1
        event_id = file_id((node.log.path / rel).read_bytes())
        if event_id is None or event_path(event_id) != rel:
            report.problems.append(f"log file {rel} is not named after its event id")
        elif store.get(event_id) is None:
            report.problems.append(f"log file {rel} is not imported; run `agatha sync`")

    fresh = SQLiteEventStore(":memory:")
    rows = list(store.rows())
    for row in rows:
        fresh.append(row.body)
    rebuilt = {r.body: r.status for r in fresh.rows()}
    for row in rows:
        report.rows += 1
        again = rebuilt.get(row.body)
        if again is not row.status:
            report.problems.append(
                f"event {row.id} (row {row.seq}) is {row.status.value} in the store, "
                f"{again.value if again else 'missing'} when rebuilt"
            )
    valid = fresh.valid_events()
    report.valid = len(valid)
    fresh.close()
    report.invalid = invalid_rows(node)

    state = project(valid)
    stored = read_tables(node.db).to_json() if has_tables(node.db) else None
    if stored != state.to_json():
        report.problems.append(
            "no stored projection" if stored is None else "stored projection differs from the log"
        )
        if repair:
            write_tables(node.db, state)
            report.repaired = True
            report.problems = [p for p in report.problems if "projection" not in p]
    return report
