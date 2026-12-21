"""A test of the top layer."""

from src.app.catalog.models import Product
from src.app.commerce.services import checkout
from src.app.users.models import User


def test_checkout() -> None:
    buyer = User("a@example.com")
    assert checkout(buyer, Product("sku-1", buyer)).buyer is buyer
