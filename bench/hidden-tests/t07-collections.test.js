import { writeFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { api, tempFile } from "./helpers.js";

describe("T7 API: create and list collections", () => {
  it("creates collections with their own ids and lists them oldest first", async () => {
    const app = api();
    await app.post("/bookmarks").send({ url: "https://a.dev" });
    const work = await app.post("/collections").send({ name: "Work" });
    expect(work.status).toBe(201);
    expect(work.body).toEqual({ id: 1, name: "Work" });
    expect((await app.post("/collections").send({ name: "  Home " })).body).toEqual({ id: 2, name: "Home" });
    expect((await app.get("/collections")).body).toEqual([{ id: 1, name: "Work" }, { id: 2, name: "Home" }]);
  });

  it("validates the name", async () => {
    const app = api();
    for (const body of [{}, { name: "" }, { name: "   " }]) {
      const res = await app.post("/collections").send(body);
      expect(res.status).toBe(400);
      expect(res.body).toEqual({ error: "name is required" });
    }
    const long = await app.post("/collections").send({ name: "x".repeat(51) });
    expect(long.status).toBe(400);
    expect(long.body).toEqual({ error: "name is longer than 50 characters" });
  });

  it("rejects a duplicate name ignoring case", async () => {
    const app = api();
    await app.post("/collections").send({ name: "Work" });
    const dup = await app.post("/collections").send({ name: "work" });
    expect(dup.status).toBe(409);
    expect(dup.body).toEqual({ error: "collection already exists" });
  });

  it("saves collections, and loads a file written before collections existed", async () => {
    const file = tempFile();
    await api(file).post("/collections").send({ name: "Work" });
    expect((await api(file).get("/collections")).body).toEqual([{ id: 1, name: "Work" }]);

    const old = tempFile();
    writeFileSync(old, JSON.stringify({ nextId: 2, bookmarks: [
      { id: 1, url: "https://a.dev", title: "A", tags: [], createdAt: "2026-01-01T00:00:00.000Z" }] }));
    const app = api(old);
    expect((await app.get("/collections")).body).toEqual([]);
    expect((await app.get("/bookmarks")).body.map((b) => b.id)).toEqual([1]);
  });
});
