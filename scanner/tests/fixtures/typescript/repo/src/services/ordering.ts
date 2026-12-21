// Middle layer: uses the domain below it and the repository.
import { Order } from "../domain/order";
import { save } from "../repo/orders";

export function place(orderId: string, amount: number): string {
  return save(new Order(orderId, amount));
}
