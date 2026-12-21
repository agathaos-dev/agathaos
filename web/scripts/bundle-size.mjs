// The bundle-size check (performance task d96698db), run in CI after `pnpm build`:
// the entry chunk index.html loads stays under 300 kB, and no chunk reaches the
// 500 kB at which Vite warns. Prints what the first page loads.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const DIST = new URL("../dist/", import.meta.url).pathname;
const ENTRY_LIMIT = 300 * 1000;
const CHUNK_LIMIT = 500 * 1000;

const html = readFileSync(join(DIST, "index.html"), "utf8");
const entry = /<script type="module"[^>]*src="\/([^"]+\.js)"/.exec(html)?.[1];
if (entry === undefined) {
  throw new Error("dist/index.html loads no module script: run `pnpm build` first");
}
const preloaded = [...html.matchAll(/<link rel="modulepreload"[^>]*href="\/([^"]+\.js)"/g)].map((m) => m[1]);
const size = (path) => statSync(join(DIST, path)).size;
const kb = (bytes) => `${(bytes / 1000).toFixed(1)} kB`;

const failures = [];
if (size(entry) >= ENTRY_LIMIT) {
  failures.push(`entry ${entry} is ${kb(size(entry))}, limit ${kb(ENTRY_LIMIT)}`);
}
for (const name of readdirSync(join(DIST, "assets")).filter((n) => n.endsWith(".js"))) {
  const bytes = size(join("assets", name));
  if (bytes >= CHUNK_LIMIT) {
    failures.push(`chunk assets/${name} is ${kb(bytes)}, limit ${kb(CHUNK_LIMIT)}`);
  }
}
const first = [entry, ...preloaded];
console.log(`entry ${entry}: ${kb(size(entry))}`);
console.log(`first page loads ${first.length} scripts, ${kb(first.reduce((sum, p) => sum + size(p), 0))}`);
if (failures.length > 0) {
  console.error(failures.join("\n"));
  process.exit(1);
}
