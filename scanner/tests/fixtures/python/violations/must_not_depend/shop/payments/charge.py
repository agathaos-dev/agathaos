"""Payments now reserves stock: shop.payments depends on shop.inventory."""

from shop.domain.order import Order
from shop.inventory.stock import reserve


def charge(order: Order) -> int:
    if not reserve(order.order_id):
        return 0
    return order.amount
