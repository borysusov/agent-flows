import { describe, expect, it } from "vitest";
import { bm, tempFile } from "./helpers.js";

function seeded() {
  const file = tempFile();
  bm(file, "add", "https://example.com/node", "--title", "Node docs");
  bm(file, "add", "https://news.dev", "--title", "Daily news");
  bm(file, "add", "https://EXAMPLE.org", "--title", "Other");
  return file;
}

describe("T3 CLI: search bookmarks by text", () => {
  it("matches title or URL ignoring case, oldest first, in list format", () => {
    const r = bm(seeded(), "search", "example");
    expect(r.status).toBe(0);
    expect(r.stdout).toBe("1  Node docs  https://example.com/node\n3  Other  https://EXAMPLE.org\n");
  });

  it("matches the title too", () => {
    expect(bm(seeded(), "search", "DAILY").stdout).toBe("2  Daily news  https://news.dev\n");
  });

  it("prints nothing and exits 0 when nothing matches", () => {
    const r = bm(seeded(), "search", "zzz");
    expect(r.status).toBe(0);
    expect(r.stdout).toBe("");
  });

  it("is a usage error without text", () => {
    expect(bm(seeded(), "search").status).toBe(2);
  });
});
