// The database. Only src/repo may reference it (only_via).
export function connect(url: string): { url: string } {
  return { url };
}
