"""The bottom layer calls the top layer: shop.domain references shop.api."""

from shop.api.orders import post_order


class Order:
    def __init__(self, order_id: str, amount: int) -> None:
        self.order_id = order_id
        self.amount = amount

    def resubmit(self) -> str:
        return post_order(self.order_id, self.amount)
