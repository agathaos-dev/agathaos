"""Placing an order."""

from src.app.commerce.models.order import Order


def checkout(order: Order) -> Order:
    return order
