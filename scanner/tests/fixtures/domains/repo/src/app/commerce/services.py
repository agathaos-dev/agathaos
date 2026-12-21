"""Top layer: placing an order."""

from ..catalog.models import Product
from ..users.models import User
from .models import Order


def checkout(buyer: User, product: Product) -> Order:
    return Order(buyer, product)
