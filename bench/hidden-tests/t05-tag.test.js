import { describe, expect, it } from "vitest";
import { bm, tempFile } from "./helpers.js";

describe("T5 CLI: add tags to a bookmark", () => {
  it("adds normalised tags, keeps existing ones, prints the line, saves", () => {
    const file = tempFile();
    bm(file, "add", "https://a.dev", "--title", "A", "--tag", "a");
    const r = bm(file, "tag", "1", "B", "c", "b");
    expect(r.status).toBe(0);
    expect(r.stdout).toBe("1  A  https://a.dev  [a, b, c]\n");
    expect(bm(file, "list").stdout).toBe("1  A  https://a.dev  [a, b, c]\n");
  });

  it("fails with exit 1 on an unknown id", () => {
    const r = bm(tempFile(), "tag", "7", "x");
    expect(r.status).toBe(1);
    expect(r.stderr).toContain("bookmark not found");
  });

  it("is a usage error without id or tags", () => {
    const file = tempFile();
    bm(file, "add", "https://a.dev");
    expect(bm(file, "tag").status).toBe(2);
    expect(bm(file, "tag", "1").status).toBe(2);
  });
});
