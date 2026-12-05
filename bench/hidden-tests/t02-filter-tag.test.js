import { describe, expect, it } from "vitest";
import { api } from "./helpers.js";

async function seeded() {
  const app = api();
  await app.post("/bookmarks").send({ url: "https://a.dev", tags: ["dev"] });
  await app.post("/bookmarks").send({ url: "https://b.dev", tags: ["fun"] });
  await app.post("/bookmarks").send({ url: "https://c.dev", tags: ["dev", "fun"] });
  return app;
}

describe("T2 API: filter the bookmark list by tag", () => {
  it("returns only bookmarks with the tag, oldest first", async () => {
    const res = await (await seeded()).get("/bookmarks?tag=dev");
    expect(res.status).toBe(200);
    expect(res.body.map((b) => b.id)).toEqual([1, 3]);
  });

  it("ignores case", async () => {
    expect((await (await seeded()).get("/bookmarks?tag=Dev")).body.map((b) => b.id)).toEqual([1, 3]);
  });

  it("returns [] for an unused tag and everything without a tag", async () => {
    const app = await seeded();
    const none = await app.get("/bookmarks?tag=nope");
    expect(none.status).toBe(200);
    expect(none.body).toEqual([]);
    expect((await app.get("/bookmarks")).body.map((b) => b.id)).toEqual([1, 2, 3]);
  });
});
