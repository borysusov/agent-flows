import { execFileSync, spawnSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;

function bm(file, ...args) {
  return spawnSync("node", [CLI, ...args], { env: { ...process.env, BOOKMARKS_FILE: file }, encoding: "utf8" });
}

function tempFile() {
  return join(mkdtempSync(join(tmpdir(), "bm-")), "bookmarks.json");
}

describe("bm CLI", () => {
  it("adds and lists bookmarks", () => {
    const file = tempFile();
    expect(bm(file, "add", "https://a.dev", "--title", "A", "--tag", "Dev", "--tag", "js").stdout).toBe(
      "1  A  https://a.dev  [dev, js]\n",
    );
    bm(file, "add", "https://b.dev");
    expect(bm(file, "list").stdout).toBe("1  A  https://a.dev  [dev, js]\n2  https://b.dev  https://b.dev\n");
  });

  it("exits 1 on invalid input and 2 on bad usage", () => {
    const file = tempFile();
    const bad = bm(file, "add", "ftp://a.dev");
    expect(bad.status).toBe(1);
    expect(bad.stderr).toContain("only http and https");
    expect(bm(file, "nope").status).toBe(2);
    expect(bm(file, "add").status).toBe(2);
  });

  it("prints nothing for an empty list", () => {
    expect(execFileSync("node", [CLI, "list"], { env: { ...process.env, BOOKMARKS_FILE: tempFile() } }).toString()).toBe("");
  });
});
