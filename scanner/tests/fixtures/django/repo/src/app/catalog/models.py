"""Products, owned by a user."""

from src.app.users.models import User


class Product:
    def __init__(self, sku: str, owner: User) -> None:
        self.sku = sku
        self.owner = owner
