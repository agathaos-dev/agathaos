"""Batch signatures of person drafts: one passkey assertion signs several drafts.

The format is core's (SPEC section 3, "Batch signatures"; decision 0106): the
challenge is `ids.batch_challenge` over the sorted ids, and core verifies each
event alone when it is stored (CLAUDE.md, invariant 1), so nothing here checks
an assertion. This module decides what a node puts in a batch (decision 0113):

- unsigned drafts of one team, signed in the order they were made, holding every
  unsigned draft they have among their parents (`agatha_node.drafts.blockers`):
  a draft whose parent is left out would stay pending;
- all of this node's person, all ready, `BATCH_MIN` to `BATCH_MAX` of them;
- none that a batch never signs (`validate.batch_excluded`): those are signed
  alone, one gesture each. Replicas (`replicates`) of access events may join;
- a `person.added` or `role.granted` that is no replica only in an invitation
  batch (`validate.invitation_problem`, decision e8b629c5): one person added and
  granted roles with one passkey prompt, and nothing else in the batch.

Submitting stops at the first invalid event: it is stored and flagged (never
dropped, invariant 2) and stays a draft, as do the drafts after it, which are
not submitted. A batch is not atomic, so the events stored before it stand.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from agatha_core.ids import BATCH_MAX, BATCH_MIN
from agatha_core.store import AppendResult
from agatha_core.validate import Status, batch_excluded, in_invitation, invitation_problem

from agatha_node import drafts
from agatha_node.config import Home
from agatha_node.team import TeamNode

SCHEME = "webauthn-es256-batch"
NOT_SUBMITTED = "not_submitted"


class BatchRefused(Exception):
    """Drafts that cannot be signed together; `status` is the HTTP status to answer."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Batch:
    team: str
    person: str
    drafts: tuple[drafts.Draft, ...]  # signing order: the order they were made

    @property
    def ids(self) -> list[str]:
        """The signature's `batch`: the drafts' ids, sorted."""
        return sorted(d.id for d in self.drafts if d.id is not None)

    def signature(self, key: str, value: str, authenticator: str, client: str) -> dict[str, Any]:
        """The `signature` object every event of the batch carries."""
        return {
            "scheme": SCHEME,
            "key": key,
            "batch": self.ids,
            "value": value,
            "authenticator": authenticator,
            "client": client,
        }


def plan(
    home: Home, team: str, person: str, draft_ids: Sequence[str], minimum: int = BATCH_MIN
) -> Batch:
    """The batch of `draft_ids` (in any order), or BatchRefused saying why not.
    `minimum` 1: one team's part of a batch over several logs (`agatha_node.replicas`)."""
    if not minimum <= len(draft_ids) <= BATCH_MAX:
        raise BatchRefused(
            422, f"a batch signs {BATCH_MIN} to {BATCH_MAX} drafts; sign a single draft alone"
        )
    if len(set(draft_ids)) != len(draft_ids):
        raise BatchRefused(422, "the batch lists a draft twice")
    known = {d.id: d for d in drafts.all_drafts(home) if d.id is not None}
    chosen: list[drafts.Draft] = []
    for draft_id in draft_ids:
        draft = known.get(draft_id)
        if draft is None:
            raise BatchRefused(404, f"no draft {draft_id} on this node")
        short = draft.short or draft_id
        if draft.team != team or draft.pending_team:
            raise BatchRefused(404, f"no draft {short} in team {team}")
        if not draft.ready:
            raise BatchRefused(409, f"draft {short} is not ready to sign")
        if batch_excluded(draft.body):
            raise BatchRefused(
                422, f"{draft.body['type']} is signed alone, never in a batch (draft {short})"
            )
        if draft.person != person:
            raise BatchRefused(403, f"draft {short} is not {person}'s")
        chosen.append(draft)
    wanted = {d.id for d in chosen}
    chain = drafts.person_drafts(home, team, person)
    for draft in chosen:
        missing = next((b for b in drafts.blockers(home, draft, chain) if b not in wanted), None)
        if missing is not None:
            raise BatchRefused(
                409,
                f"sign or discard draft {drafts.short_id(missing)} first, or add it to the "
                f"batch: draft {draft.short} needs it",
            )
    if any(in_invitation(d.body) for d in chosen):
        problem = invitation_problem([d.body for d in chosen])
        if problem is not None:
            raise BatchRefused(422, f"{problem}; sign these drafts one by one")
    return Batch(team, person, tuple(d for d in chain if d.id in wanted))


@dataclass(frozen=True)
class Outcome:
    draft: drafts.Draft
    result: AppendResult | None  # None: not submitted

    def to_doc(self) -> dict[str, Any]:
        result = self.result
        return {
            "id": self.draft.id,
            "short": self.draft.short,
            "type": self.draft.body["type"],
            "status": NOT_SUBMITTED if result is None else result.status.value,
            "reason": "" if result is None else result.reason,
            "detail": "" if result is None else result.detail,
            "duplicate": False if result is None else result.duplicate,
        }


def submit(home: Home, node: TeamNode, batch: Batch, signature: Mapping[str, Any]) -> list[Outcome]:
    """Store the signed events in signing order, up to the first invalid one; drafts
    of the events stored valid or pending are removed. The projection is refreshed
    once, at the end."""
    outcomes: list[Outcome] = []
    stopped = False
    for draft in batch.drafts:
        if stopped:
            outcomes.append(Outcome(draft, None))
            continue
        result = node.submit(drafts.signed_event(draft, signature))
        outcomes.append(Outcome(draft, result))
        if result.status is Status.INVALID:
            stopped = True
        else:
            drafts.remove(home, draft)
    stored = [o.result for o in outcomes if o.result is not None]
    if any(r.status is Status.VALID and not r.duplicate for r in stored):
        node.refresh()
    return outcomes
