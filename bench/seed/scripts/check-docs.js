// CI check: every exported function or class in src/ has a /** ... */ comment right above it.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const dir = new URL("../src/", import.meta.url).pathname;
const missing = [];
for (const name of readdirSync(dir, { recursive: true })) {
  if (!name.endsWith(".js")) continue;
  const lines = readFileSync(join(dir, name), "utf8").split("\n");
  lines.forEach((line, i) => {
    const m = line.match(/^export\s+(?:async\s+)?(?:function\*?|class)\s+(\w+)/);
    if (m && !(lines[i - 1] ?? "").trim().endsWith("*/")) missing.push(`src/${name}:${i + 1} ${m[1]}`);
  });
}
if (missing.length) {
  console.error(`Exported functions and classes need a /** */ doc comment right above them:\n${missing.join("\n")}`);
  process.exit(1);
}
