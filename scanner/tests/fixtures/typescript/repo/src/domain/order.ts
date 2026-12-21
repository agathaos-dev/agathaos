// Bottom layer: the order entity. References nothing else in src.
export class Order {
  constructor(
    readonly orderId: string,
    readonly amount: number,
  ) {}
}
