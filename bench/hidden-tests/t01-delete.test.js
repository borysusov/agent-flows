import { describe, expect, it } from "vitest";
import { api, bm, tempFile } from "./helpers.js";

describe("T1 API: delete a bookmark", () => {
  it("deletes, then 404s on get and drops it from the list", async () => {
    const app = api();
    await app.post("/bookmarks").send({ url: "https://a.dev" });
    await app.post("/bookmarks").send({ url: "https://b.dev" });
    const del = await app.delete("/bookmarks/2");
    expect(del.status).toBe(204);
    expect(del.text).toBe("");
    expect((await app.get("/bookmarks/2")).status).toBe(404);
    expect((await app.get("/bookmarks")).body.map((b) => b.id)).toEqual([1]);
  });

  it("404s on an unknown id", async () => {
    const res = await api().delete("/bookmarks/99");
    expect(res.status).toBe(404);
    expect(res.body).toEqual({ error: "bookmark not found" });
  });

  it("never reuses a deleted id", async () => {
    const app = api();
    await app.post("/bookmarks").send({ url: "https://a.dev" });
    await app.post("/bookmarks").send({ url: "https://b.dev" });
    await app.delete("/bookmarks/2");
    expect((await app.post("/bookmarks").send({ url: "https://c.dev" })).body.id).toBe(3);
  });

  it("saves the deletion to the file", async () => {
    const file = tempFile();
    await api(file).post("/bookmarks").send({ url: "https://a.dev" });
    await api(file).delete("/bookmarks/1");
    expect(bm(file, "list").stdout).toBe("");
  });
});
