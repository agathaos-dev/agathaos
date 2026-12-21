// Inventory: payments must not depend on it (must_not_depend).
export function reserve(orderId: string): boolean {
  return orderId !== "";
}
