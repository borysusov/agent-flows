import { describe, expect, it } from "vitest";
import { api, stored, tempFile } from "./helpers.js";

describe("T4 API: edit a bookmark's title and tags", () => {
  it("changes the title, records updatedAt, and GET shows it", async () => {
    const app = api();
    await app.post("/bookmarks").send({ url: "https://a.dev", title: "Old" });
    const res = await app.patch("/bookmarks/1").send({ title: "New" });
    expect(res.status).toBe(200);
    expect(res.body).toMatchObject({ id: 1, url: "https://a.dev", title: "New" });
    expect(Number.isNaN(Date.parse(res.body.updatedAt))).toBe(false);
    expect((await app.get("/bookmarks/1")).body.title).toBe("New");
  });

  it("replaces tags, normalised", async () => {
    const app = api();
    await app.post("/bookmarks").send({ url: "https://a.dev", tags: ["old"] });
    const res = await app.patch("/bookmarks/1").send({ tags: [" Dev", "dev", "JS"] });
    expect(res.body.tags).toEqual(["dev", "js"]);
  });

  it("applies the create rules to the title", async () => {
    const app = api();
    await app.post("/bookmarks").send({ url: "https://a.dev", title: "T" });
    expect((await app.patch("/bookmarks/1").send({ title: "x".repeat(201) })).status).toBe(400);
    expect((await app.patch("/bookmarks/1").send({ title: "" })).body.title).toBe("https://a.dev");
  });

  it("refuses to change the url", async () => {
    const app = api();
    await app.post("/bookmarks").send({ url: "https://a.dev" });
    const res = await app.patch("/bookmarks/1").send({ url: "https://b.dev" });
    expect(res.status).toBe(400);
    expect(res.body).toEqual({ error: "url cannot be changed" });
    expect((await app.get("/bookmarks/1")).body.url).toBe("https://a.dev");
  });

  it("404s on an unknown id", async () => {
    const res = await api().patch("/bookmarks/9").send({ title: "x" });
    expect(res.status).toBe(404);
    expect(res.body).toEqual({ error: "bookmark not found" });
  });

  it("has no updatedAt on a bookmark never edited", async () => {
    const res = await api().post("/bookmarks").send({ url: "https://a.dev" });
    expect(res.body.updatedAt).toBeUndefined();
  });

  it("saves the change to the file", async () => {
    const file = tempFile();
    await api(file).post("/bookmarks").send({ url: "https://a.dev" });
    await api(file).patch("/bookmarks/1").send({ title: "Saved" });
    expect(stored(file)[0].title).toBe("Saved");
  });
});
