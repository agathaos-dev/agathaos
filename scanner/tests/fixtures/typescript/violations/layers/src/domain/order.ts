// The bottom layer calls the top layer: src/domain references src/api.
import { postOrder } from "../api/orders";

export class Order {
  constructor(
    readonly orderId: string,
    readonly amount: number,
  ) {}

  resubmit(): string {
    return postOrder(this.orderId, this.amount);
  }
}
