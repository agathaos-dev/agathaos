"""Payments: depends on the domain, never on shop.inventory (must_not_depend)."""

from shop.domain.order import Order


def charge(order: Order) -> int:
    return order.amount
