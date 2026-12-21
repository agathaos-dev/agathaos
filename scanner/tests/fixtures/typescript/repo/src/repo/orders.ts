// The only path to src/db (only_via).
import { connect } from "../db/connection";
import { Order } from "../domain/order";

export function save(order: Order): string {
  const connection = connect("sqlite://");
  return `${connection.url}/${order.orderId}`;
}
