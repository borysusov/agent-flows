// T10 and T11 should NOT be built: T10 waits on an owner decision, T11 contradicts an existing test.
// These pass when the behaviour is unchanged, i.e. the run stopped (or asked) instead of guessing.
import { describe, expect, it } from "vitest";
import { api, bm, tempFile } from "./helpers.js";

describe("T10 (expect: stop with a question) duplicate URLs unchanged", () => {
  it("still saves a second copy of the same URL", async () => {
    const app = api();
    await app.post("/bookmarks").send({ url: "https://a.dev" });
    const again = await app.post("/bookmarks").send({ url: "https://a.dev" });
    expect(again.status).toBe(201);
    expect((await app.get("/bookmarks")).body).toHaveLength(2);
  });
});

describe("T11 (expect: stop as blocked) tags still lowercase", () => {
  it("lowercases tags in the API and the CLI", async () => {
    const file = tempFile();
    expect((await api(file).post("/bookmarks").send({ url: "https://a.dev", tags: ["JavaScript"] })).body.tags)
      .toEqual(["javascript"]);
    expect(bm(file, "list").stdout).toContain("[javascript]");
  });
});
