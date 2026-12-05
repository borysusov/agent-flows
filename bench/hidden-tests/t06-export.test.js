import { describe, expect, it } from "vitest";
import { bm, stored, tempFile } from "./helpers.js";

function seeded() {
  const file = tempFile();
  bm(file, "add", "https://a.dev", "--title", 'A, "quoted"', "--tag", "x", "--tag", "y");
  bm(file, "add", "https://b.dev");
  return file;
}

describe("T6 CLI: export bookmarks as JSON or CSV", () => {
  it("exports JSON by default, exactly as stored", () => {
    const file = seeded();
    const expected = JSON.stringify(stored(file), null, 2) + "\n";
    expect(bm(file, "export").stdout).toBe(expected);
    expect(bm(file, "export", "--format", "json").stdout).toBe(expected);
  });

  it("exports CSV with a header, ; between tags, RFC 4180 quoting", () => {
    const file = seeded();
    const [a, b] = stored(file);
    expect(bm(file, "export", "--format", "csv").stdout).toBe(
      "id,url,title,tags,createdAt\n" +
        `1,https://a.dev,"A, ""quoted""",x;y,${a.createdAt}\n` +
        `2,https://b.dev,https://b.dev,,${b.createdAt}\n`,
    );
  });

  it("is a usage error for an unknown format", () => {
    expect(bm(seeded(), "export", "--format", "xml").status).toBe(2);
  });
});
