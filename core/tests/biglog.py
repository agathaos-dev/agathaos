"""Large signed team logs for the performance tests and benchmark (test-only).

`big_log(n)` builds a deterministic log of about `n` valid events with the event
types a busy team emits: tasks, proposals, decisions and their signatures and
supersessions, queues, dependencies, sessions, deliveries, evidence and signals,
with concurrent branches so ancestry, conflicts and the inbox have work to do.
The same `n` gives the same bytes on every run (fixed seeds, RFC 6979 nonces).
"""

from __future__ import annotations

import random
from functools import cache
from typing import Any

from testkit import log_builder

API = "github.com/acme/api"
FILE = {"kind": "file", "repo": API, "path": "src/pay.py", "commit": "c0"}
PEOPLE = ("p_luis", "p_ana", "p_bea")


class _Builder(log_builder.LogBuilder):  # type: ignore[misc,name-defined]
    """The reference builder with heads kept as events are emitted, not recomputed."""

    def __init__(self) -> None:
        super().__init__()
        self._heads: set[str] = set()

    def heads(self) -> list[str]:
        return sorted(self._heads)

    def emit(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        event: dict[str, Any] = super().emit(*args, **kwargs)
        self._heads -= set(event["parents"])
        self._heads.add(event["id"])
        return event


@cache
def big_log(n: int, seed: int = 7) -> tuple[dict[str, Any], ...]:
    """About `n` events (a few more at most), in emission order."""
    rng = random.Random(seed)
    log = _Builder()
    log.create_team("p_luis")
    log.grant("p_luis", "p_luis", "decider")
    log.grant("p_luis", "p_luis", "dev")
    log.register_node_key("p_luis", "k_luis_mac")
    log.register_node_key("p_luis", "k_ci", node="n_ci")
    log.onboard("p_luis", "p_ana", ["dev"], node_key="k_ana_mac")
    log.onboard("p_luis", "p_bea", ["decider", "dev"], node_key="k_bea_mac")
    basis = {"algorithm": "queue/1", "events": [log.events[0]["id"]]}
    initiatives: list[str] = []
    tasks: list[str] = []
    proposals: list[str] = []
    decisions: list[str] = []
    signed: list[str] = []
    sessions: list[str] = []
    signals: list[str] = []
    queues: list[str] = []

    def emit(type_: str, actor: dict[str, Any], data: dict[str, Any], **kw: Any) -> str:
        return str(log.emit(type_, actor, data, **kw)["id"])

    def agent() -> dict[str, Any]:
        return dict(log.agent(rng.choice(PEOPLE)))

    def fork() -> list[str] | None:
        """Now and then, an event concurrent with the last few."""
        if len(log.events) > 40 and rng.random() < 0.15:
            return [log.events[-rng.randint(2, 8)]["id"]]
        return None

    while len(log.events) < n:
        roll = rng.random()
        parents = fork()
        kw: dict[str, Any] = {} if parents is None else {"parents": parents}
        if not initiatives or roll < 0.01:
            initiatives.append(
                emit(
                    "initiative.created",
                    log.person("p_luis"),
                    {"title": f"Initiative {len(initiatives)}", "repos": [API], "priority": 1},
                )
            )
        elif roll < 0.20 or len(tasks) < 3:
            tasks.append(
                emit(
                    "task.created",
                    log.person("p_luis"),
                    {"initiative": rng.choice(initiatives), "title": f"Task {len(tasks)}"},
                    **kw,
                )
            )
        elif roll < 0.25:
            proposals.append(
                emit(
                    "task.proposed",
                    agent(),
                    {"initiative": rng.choice(initiatives), "title": f"Proposal {len(proposals)}"},
                    **kw,
                )
            )
        elif roll < 0.33:
            decisions.append(
                emit(
                    "decision.proposed",
                    agent(),
                    {
                        "subject": f"Question {len(decisions)}",
                        "alternatives": ["backoff", "queue"],
                        "recommended": 0,
                        "scope": "team",
                        "anchors": [FILE],
                    },
                    **kw,
                )
            )
        elif roll < 0.38 and decisions:
            proposal = rng.choice(decisions[-20:])
            who = rng.choice(("p_luis", "p_bea"))
            emit(
                "decision.signed",
                log.person(who),
                {"proposal": proposal, "choice": rng.randint(0, 1)},
                **kw,
            )
            signed.append(proposal)
        elif roll < 0.40 and len(signed) > 1:
            original, replacement = rng.sample(signed[-10:], 2)
            emit(
                "decision.superseded",
                log.person("p_bea"),
                {"original": original, "by": replacement},
                **kw,
            )
        elif roll < 0.48:
            person = rng.choice(PEOPLE)
            queue = rng.sample(tasks[-30:], min(3, len(tasks[-30:])))
            queues.append(
                emit(
                    "queue.proposed",
                    log.system("n_ci", "agatha"),
                    {"person": person, "tasks": queue, "basis": basis},
                    **kw,
                )
            )
            if rng.random() < 0.5:
                emit(
                    "queue.confirmed",
                    log.person(person),
                    {"proposal": queues[-1], "tasks": queue},
                )
        elif roll < 0.53:
            source, target = rng.sample(tasks[-50:], 2)
            dependency = emit(
                "dependency.proposed",
                agent(),
                {"from": source, "to": target, "origin": "declared", "anchors": []},
                **kw,
            )
            if rng.random() < 0.6:
                emit("dependency.confirmed", log.person("p_luis"), {"proposal": dependency})
        elif roll < 0.68:
            sessions.append(
                emit(
                    "session.started",
                    agent(),
                    {"task": rng.choice(tasks[-50:]), "trace_level": 2},
                    **kw,
                )
            )
        elif roll < 0.74 and sessions:
            session = rng.choice(sessions[-20:])
            starter = next(e for e in reversed(log.events) if e["id"] == session)
            emit("session.ended", dict(starter["actor"]), {"session": session})
        elif roll < 0.84 and sessions:
            emit(
                "evidence.recorded",
                agent(),
                {
                    "kind": "tests",
                    "result": rng.choice(("passed", "failed")),
                    "refs": [],
                    "anchors": [],
                    "session": rng.choice(sessions[-20:]),
                },
                **kw,
            )
        elif roll < 0.90 and sessions:
            emit(
                "delivery.observed",
                log.system("n_ci"),
                {
                    "kind": "commit",
                    "repo": API,
                    "ref": f"{rng.getrandbits(160):040x}",
                    "session": rng.choice(sessions[-20:]),
                    "anchors": [],
                },
                **kw,
            )
        elif roll < 0.95:
            signals.append(
                emit(
                    "signal.raised",
                    agent(),
                    {"severity": rng.randint(1, 3), "reason": "leak", "anchors": [FILE]},
                    **kw,
                )
            )
        elif proposals:
            emit("proposal.dismissed", log.person("p_luis"), {"proposal": proposals.pop()})
    return tuple(log.events)
