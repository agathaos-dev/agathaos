"""Event ids, signed messages (single and batch) and storage paths (spec sections 3 and 10)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from typing import Any

from agatha_core.canonical import canonical_bytes

FORMAT = "agatha/v0"
ID_PATTERN = re.compile(r"sha256:[0-9a-f]{64}")
BATCH_MIN = 2  # event ids in a batch signature (spec section 3, "Batch signatures")
BATCH_MAX = 32
# Proposals one `dependency.confirmed` or `proposal.dismissed` lists in `proposals`
# (spec section 6, "Lists of proposals").
PROPOSALS_MIN = 2
PROPOSALS_MAX = 256


def body(event: Mapping[str, Any]) -> dict[str, Any]:
    """The event without `id` and `signature`."""
    return {k: v for k, v in event.items() if k not in ("id", "signature")}


def compute_id(event: Mapping[str, Any]) -> str:
    """`sha256:` + hex SHA-256 of the canonical body. Raises FormatError."""
    return "sha256:" + hashlib.sha256(canonical_bytes(body(event))).hexdigest()


def is_event_id(value: object) -> bool:
    return isinstance(value, str) and ID_PATTERN.fullmatch(value) is not None


def signed_message(event_id: str) -> bytes:
    """M = "agatha/v0:" + id, UTF-8 encoded."""
    return (FORMAT + ":" + event_id).encode("utf-8")


def webauthn_challenge(event_id: str) -> bytes:
    """The WebAuthn challenge of a person event: SHA-256(M)."""
    return hashlib.sha256(signed_message(event_id)).digest()


def batch_message(batch: Sequence[str]) -> bytes:
    """M_B = "agatha/v0:batch:" + the batch's ids joined by commas, UTF-8 encoded."""
    return (FORMAT + ":batch:" + ",".join(batch)).encode("utf-8")


def batch_challenge(batch: Sequence[str]) -> bytes:
    """The WebAuthn challenge of a batch of person events: SHA-256(M_B)."""
    return hashlib.sha256(batch_message(batch)).digest()


def batch_problem(batch: object, event_id: str) -> str | None:
    """Why `batch` is not the batch of a signature over `event_id`, or None: sorted event
    ids without repeats, BATCH_MIN to BATCH_MAX of them, `event_id` among them."""
    if not isinstance(batch, list) or not all(is_event_id(i) for i in batch):
        return "must be a list of event ids"
    if batch != sorted(set(batch)):
        return "must be sorted and without repeats"
    if not BATCH_MIN <= len(batch) <= BATCH_MAX:
        return f"must hold {BATCH_MIN} to {BATCH_MAX} event ids"
    if event_id not in batch:
        return "must hold the event's id"
    return None


def event_path(event_id: str) -> str:
    """Storage path inside the team log repository (spec section 10)."""
    digest = event_id.removeprefix("sha256:")
    return f"events/{digest[:2]}/{digest}.json"


def event_file_bytes(event: Mapping[str, Any]) -> bytes:
    """File content of an event in the team log: full event, canonical, trailing newline."""
    return canonical_bytes(dict(event)) + b"\n"
