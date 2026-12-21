"""A script that seeds users."""

from src.app.users.models import User


def seed() -> list[User]:
    return [User("seed@example.com")]
