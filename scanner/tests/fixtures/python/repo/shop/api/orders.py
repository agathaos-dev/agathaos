"""Top layer: calls the services below it."""

from shop.services.ordering import place


def post_order(order_id: str, amount: int) -> str:
    return place(order_id, amount)
