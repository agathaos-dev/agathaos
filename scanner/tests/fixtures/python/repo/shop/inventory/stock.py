"""Inventory: payments must not depend on it (must_not_depend)."""


def reserve(order_id: str) -> bool:
    return order_id != ""
