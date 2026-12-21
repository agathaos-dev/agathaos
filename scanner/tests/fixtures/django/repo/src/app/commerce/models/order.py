"""An order of a product by a user: commerce's own models subpackage."""

from src.app.catalog.models import Product
from src.app.users.models import User


class Order:
    def __init__(self, buyer: User, product: Product) -> None:
        self.buyer = buyer
        self.product = product
