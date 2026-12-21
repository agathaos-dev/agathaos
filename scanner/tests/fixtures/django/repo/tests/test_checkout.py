"""A test of commerce."""

from src.app.catalog.models import Product
from src.app.commerce.models.order import Order
from src.app.commerce.services.checkout import checkout
from src.app.users.models import User


def test_checkout() -> None:
    buyer = User("a@example.com")
    order = Order(buyer, Product("sku-1", buyer))
    assert checkout(order) is order
