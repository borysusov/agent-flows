import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { createStore } from "../src/store.js";

describe("store", () => {
  it("adds bookmarks with increasing ids and finds them oldest first", () => {
    const store = createStore();
    const a = store.add({ url: "https://a.dev", tags: ["X"] });
    const b = store.add({ url: "https://b.dev", title: "B" });
    expect(a).toMatchObject({ id: 1, url: "https://a.dev", title: "https://a.dev", tags: ["x"] });
    expect(b.id).toBe(2);
    expect(store.find().map((x) => x.id)).toEqual([1, 2]);
    expect(store.get(2).title).toBe("B");
  });

  it("persists to its file and loads it back", () => {
    const file = join(mkdtempSync(join(tmpdir(), "bm-")), "bookmarks.json");
    createStore({ file }).add({ url: "https://a.dev" });
    expect(JSON.parse(readFileSync(file, "utf8")).bookmarks).toHaveLength(1);
    const again = createStore({ file });
    expect(again.find()).toHaveLength(1);
    expect(again.add({ url: "https://b.dev" }).id).toBe(2);
  });
});
