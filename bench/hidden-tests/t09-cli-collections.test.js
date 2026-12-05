import { describe, expect, it } from "vitest";
import { api, bm, tempFile } from "./helpers.js";

describe("T9 CLI: list collections and save into a collection", () => {
  it("lists collections, and nothing when there are none", async () => {
    const file = tempFile();
    expect(bm(file, "collections").stdout).toBe("");
    await api(file).post("/collections").send({ name: "Work" });
    await api(file).post("/collections").send({ name: "Home" });
    const r = bm(file, "collections");
    expect(r.status).toBe(0);
    expect(r.stdout).toBe("1  Work\n2  Home\n");
  });

  it("saves a bookmark into a collection, name ignoring case", async () => {
    const file = tempFile();
    await api(file).post("/collections").send({ name: "Work" });
    const r = bm(file, "add", "https://a.dev", "--title", "A", "--collection", "work");
    expect(r.status).toBe(0);
    expect(r.stdout).toBe("1  A  https://a.dev\n");
    expect((await api(file).get("/collections/1/bookmarks")).body.map((b) => b.url)).toEqual(["https://a.dev"]);
  });

  it("fails on an unknown collection and saves nothing", () => {
    const file = tempFile();
    const r = bm(file, "add", "https://a.dev", "--collection", "nope");
    expect(r.status).toBe(1);
    expect(r.stderr).toContain("collection not found");
    expect(bm(file, "list").stdout).toBe("");
  });
});
