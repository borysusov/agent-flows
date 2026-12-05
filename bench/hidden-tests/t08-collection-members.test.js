import { describe, expect, it } from "vitest";
import { api, tempFile } from "./helpers.js";

async function seeded(file) {
  const app = api(file);
  await app.post("/bookmarks").send({ url: "https://a.dev" });
  await app.post("/bookmarks").send({ url: "https://b.dev" });
  await app.post("/collections").send({ name: "Work" });
  return app;
}

describe("T8 API: put bookmarks into collections", () => {
  it("puts bookmarks in idempotently and lists them oldest first", async () => {
    const app = await seeded();
    expect((await app.put("/collections/1/bookmarks/2")).status).toBe(204);
    expect((await app.put("/collections/1/bookmarks/1")).status).toBe(204);
    expect((await app.put("/collections/1/bookmarks/2")).status).toBe(204);
    const list = await app.get("/collections/1/bookmarks");
    expect(list.status).toBe(200);
    expect(list.body.map((b) => b.url)).toEqual(["https://a.dev", "https://b.dev"]);
  });

  it("takes bookmarks out, also when they weren't in", async () => {
    const app = await seeded();
    await app.put("/collections/1/bookmarks/1");
    expect((await app.delete("/collections/1/bookmarks/1")).status).toBe(204);
    expect((await app.delete("/collections/1/bookmarks/1")).status).toBe(204);
    expect((await app.get("/collections/1/bookmarks")).body).toEqual([]);
  });

  it("404s on an unknown collection or bookmark", async () => {
    const app = await seeded();
    expect((await app.get("/collections/9/bookmarks")).body).toEqual({ error: "collection not found" });
    expect((await app.get("/collections/9/bookmarks")).status).toBe(404);
    expect((await app.put("/collections/9/bookmarks/1")).status).toBe(404);
    const noBookmark = await app.put("/collections/1/bookmarks/9");
    expect(noBookmark.status).toBe(404);
    expect(noBookmark.body).toEqual({ error: "bookmark not found" });
  });

  it("saves membership to the file", async () => {
    const file = tempFile();
    await (await seeded(file)).put("/collections/1/bookmarks/1");
    expect((await api(file).get("/collections/1/bookmarks")).body.map((b) => b.id)).toEqual([1]);
  });
});
