// The profile feature.
import { get } from "../../lib/api";

export function loadProfile(): string {
  return get("/profile");
}
