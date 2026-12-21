"""Bottom layer: the order entity. References nothing else in shop."""


class Order:
    def __init__(self, order_id: str, amount: int) -> None:
        self.order_id = order_id
        self.amount = amount
