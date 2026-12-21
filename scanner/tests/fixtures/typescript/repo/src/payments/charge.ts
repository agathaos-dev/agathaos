// Payments: depends on the domain, never on src/inventory (must_not_depend).
import { Order } from "../domain/order";

export function charge(order: Order): number {
  return order.amount;
}
