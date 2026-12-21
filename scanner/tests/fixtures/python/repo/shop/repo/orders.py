"""The only path to shop.db (only_via)."""

from shop.db.connection import connect
from shop.domain.order import Order


def save(order: Order) -> str:
    connection = connect("sqlite://")
    return connection["url"] + "/" + order.order_id
