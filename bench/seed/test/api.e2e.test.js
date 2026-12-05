import request from "supertest";
import { describe, expect, it } from "vitest";
import { createApp } from "../src/app.js";
import { createStore } from "../src/store.js";

const api = () => request(createApp({ store: createStore() }));

describe("bookmarks API (end to end)", () => {
  it("creates, lists and gets bookmarks", async () => {
    const app = api();
    const created = await app.post("/bookmarks").send({ url: "https://a.dev", title: "A", tags: ["Dev"] });
    expect(created.status).toBe(201);
    expect(created.body).toMatchObject({ id: 1, url: "https://a.dev", title: "A", tags: ["dev"] });
    expect(typeof created.body.createdAt).toBe("string");

    const list = await app.get("/bookmarks");
    expect(list.status).toBe(200);
    expect(list.body.map((b) => b.id)).toEqual([1]);

    expect((await app.get("/bookmarks/1")).body.title).toBe("A");
  });

  it("answers 400 with an error message on invalid input", async () => {
    const res = await api().post("/bookmarks").send({ url: "ftp://a.dev" });
    expect(res.status).toBe(400);
    expect(res.body.error).toContain("only http and https");
  });

  it("answers 404 for an unknown bookmark", async () => {
    const res = await api().get("/bookmarks/99");
    expect(res.status).toBe(404);
    expect(res.body).toEqual({ error: "bookmark not found" });
  });
});
