// Writes the SVGs the server draws icons with (api/lucide/) for every icon of the
// installed lucide-react that has none yet. Run it after an update of the package:
//   node scripts/lucide_svgs.mjs
// Files that exist stay as they are: two are our own, and old names are still in use.
import { existsSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const pkg = join(root, "frontend/node_modules/lucide-react");
const version = JSON.parse(readFileSync(join(pkg, "package.json"))).version;
const icons = join(pkg, "dist/esm/icons");
let written = 0;
for (const file of readdirSync(icons)) {
  if (!file.endsWith(".mjs")) continue;
  const source = readFileSync(join(icons, file), "utf8");
  // An old name only passes on the new one.
  if (!source.includes("__iconData = {")) continue;
  const name = file.slice(0, -4);
  const target = join(root, "api/lucide", `${name}.svg`);
  if (existsSync(target)) continue;
  const shapes = [
    ...source.matchAll(/\[\s*"(\w+)",\s*\{([^}]*)\}\s*,?\s*\]/g),
  ].map(
    ([, tag, attrs]) =>
      `  <${tag} ${[...attrs.matchAll(/"?([\w-]+)"?:\s*"([^"]*)"/g)]
        .filter(([, key]) => key !== "key")
        .map(([, key, value]) => `${key}="${value}"`)
        .join(" ")} />`,
  );
  if (!shapes.length) throw new Error(`${name}: no shapes found`);
  writeFileSync(
    target,
    `<!-- @license lucide-react v${version} - ISC -->
<svg
  class="lucide lucide-${name}"
  xmlns="http://www.w3.org/2000/svg"
  width="24"
  height="24"
  viewBox="0 0 24 24"
  fill="none"
  stroke="currentColor"
  stroke-width="2"
  stroke-linecap="round"
  stroke-linejoin="round"
>
${shapes.join("\n")}
</svg>
`,
  );
  written++;
}
console.log(`${written} written`);
