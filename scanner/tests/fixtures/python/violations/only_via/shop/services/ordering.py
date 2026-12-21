"""The service reaches shop.db directly instead of going through shop.repo."""

from shop.db.connection import connect
from shop.domain.order import Order
from shop.repo.orders import save


def place(order_id: str, amount: int) -> str:
    connect("sqlite://")
    return save(Order(order_id, amount))
