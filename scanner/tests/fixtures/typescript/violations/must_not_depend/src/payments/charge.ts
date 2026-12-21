// Payments now reserves stock: src/payments depends on src/inventory.
import { Order } from "../domain/order";
import { reserve } from "../inventory/stock";

export function charge(order: Order): number {
  if (!reserve(order.orderId)) {
    return 0;
  }
  return order.amount;
}
