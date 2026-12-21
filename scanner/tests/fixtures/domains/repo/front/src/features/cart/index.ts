// The cart feature.
import { get } from "../../lib/api";

export function loadCart(): string {
  return get("/cart");
}
