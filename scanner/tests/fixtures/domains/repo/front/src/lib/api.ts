// The HTTP client every feature uses.
export function get(path: string): string {
  return `GET ${path}`;
}
