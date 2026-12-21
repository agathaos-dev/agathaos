"""Middle layer: uses the domain below it and the repository."""

from shop.domain.order import Order
from shop.repo.orders import save


def place(order_id: str, amount: int) -> str:
    return save(Order(order_id, amount))
