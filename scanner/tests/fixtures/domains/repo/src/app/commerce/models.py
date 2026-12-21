"""Top layer: an order of a product by a user."""

from ..catalog.models import Product
from ..users.models import User


class Order:
    def __init__(self, buyer: User, product: Product) -> None:
        self.buyer = buyer
        self.product = product
