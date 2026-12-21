// Top layer: calls the services below it.
import { place } from "../services/ordering";

export function postOrder(orderId: string, amount: number): string {
  return place(orderId, amount);
}
