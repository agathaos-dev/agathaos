"""Notifications; it reads mechanics' jobs, so the two domains form a cycle."""

from ..mechanics.models import Job
from ..users.models import User


def send(to: User, job: Job) -> str:
    return to.email + ": " + repr(job)
