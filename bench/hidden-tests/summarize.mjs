// Per-ticket summary of a vitest JSON report: which groups (T1..T11, seed) pass fully.
import { readFileSync } from "node:fs";

const report = JSON.parse(readFileSync(process.argv[2], "utf8"));
const groups = new Map();
for (const file of report.testResults) {
  const seed = file.name.includes("/seed-");
  if (!file.assertionResults.length) {
    // the file failed to load (e.g. the code it imports is missing)
    const key = seed ? "seed" : file.name.match(/\/t(\d+)/) ? `T${Number(file.name.match(/\/t(\d+)/)[1])}` : file.name;
    const g = groups.get(key) ?? { pass: 0, fail: 0, notes: [] };
    g.fail += 1;
    g.notes.push(`file failed to load: ${(file.message || "").split("\n")[0]}`);
    groups.set(key, g);
  }
  for (const t of file.assertionResults.filter((t) => t.status === "passed" || t.status === "failed")) {
    const key = seed ? "seed" : t.ancestorTitles[0].split(" ")[0];
    const g = groups.get(key) ?? { pass: 0, fail: 0, notes: [] };
    if (t.status === "passed") g.pass += 1;
    else {
      g.fail += 1;
      g.notes.push(t.title);
    }
    groups.set(key, g);
  }
}
const order = (k) => (k === "seed" ? 0 : Number(k.slice(1)) || 99);
let full = 0;
for (const [key, g] of [...groups].sort((a, b) => order(a[0]) - order(b[0]))) {
  const ok = g.fail === 0;
  if (ok && key !== "seed") full += 1;
  console.log(`${ok ? "PASS" : "FAIL"}  ${key.padEnd(5)} ${g.pass}/${g.pass + g.fail}${ok ? "" : "  - " + g.notes.join("; ")}`);
}
console.log(`\n${full} of ${[...groups.keys()].filter((k) => k !== "seed").length} ticket groups fully pass.`);
