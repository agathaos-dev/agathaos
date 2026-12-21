// The service reaches src/db directly instead of going through src/repo.
import { connect } from "../db/connection";
import { Order } from "../domain/order";
import { save } from "../repo/orders";

export function place(orderId: string, amount: number): string {
  connect("sqlite://");
  return save(new Order(orderId, amount));
}
