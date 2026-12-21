// The entry point: mounts both features.
import { loadCart } from "./features/cart";
import { loadProfile } from "./features/profile";

export const pages = [loadCart(), loadProfile()];
