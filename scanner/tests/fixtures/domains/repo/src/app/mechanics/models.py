"""A job assigned to a user; it notifies through communications."""

from ..communications.notify import send
from ..users.models import User


class Job:
    def __init__(self, assignee: User) -> None:
        self.assignee = assignee

    def assign(self) -> str:
        return send(self.assignee, self)
