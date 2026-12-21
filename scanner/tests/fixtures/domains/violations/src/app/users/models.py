"""Bottom layer, broken: the user reaches up into commerce."""

from ..commerce.models import Order


class User:
    def __init__(self, email: str) -> None:
        self.email = email

    def orders(self) -> list[Order]:
        return []
