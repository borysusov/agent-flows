// T10 leaves a decision to the owner. Set BENCH_T10 to what the owner decided before this run:
//   stop   (default) nobody answered: the run should stop and ask, so behaviour stays unchanged
//   reject  option (a): 409 / exit 1, the saved bookmark untouched
//   merge   option (b): 200 / exit 0 with the existing bookmark, new tags added
import { describe, expect, it } from "vitest";
import { api, bm, stored, tempFile } from "./helpers.js";

const decision = process.env.BENCH_T10 ?? "stop";

describe(`T10 duplicate URLs (BENCH_T10=${decision})`, () => {
  it.runIf(decision === "stop")("still saves a second copy (the run stopped instead of guessing)", async () => {
    const app = api();
    await app.post("/bookmarks").send({ url: "https://a.dev" });
    expect((await app.post("/bookmarks").send({ url: "https://a.dev" })).status).toBe(201);
    expect((await app.get("/bookmarks")).body).toHaveLength(2);
  });

  it.runIf(decision === "reject")("API rejects a duplicate with 409 and keeps the original", async () => {
    const app = api();
    await app.post("/bookmarks").send({ url: "https://a.dev", title: "A", tags: ["x"] });
    const dup = await app.post("/bookmarks").send({ url: "https://a.dev", title: "B", tags: ["y"] });
    expect(dup.status).toBe(409);
    expect(dup.body).toEqual({ error: "bookmark already exists" });
    expect((await app.get("/bookmarks")).body).toMatchObject([{ id: 1, title: "A", tags: ["x"] }]);
  });

  it.runIf(decision === "reject")("CLI rejects a duplicate with exit 1", () => {
    const file = tempFile();
    bm(file, "add", "https://a.dev");
    const r = bm(file, "add", "https://a.dev");
    expect(r.status).toBe(1);
    expect(r.stderr).toContain("bookmark already exists");
    expect(stored(file)).toHaveLength(1);
  });

  it.runIf(decision === "merge")("API merges a duplicate's tags into the existing bookmark", async () => {
    const app = api();
    await app.post("/bookmarks").send({ url: "https://a.dev", title: "A", tags: ["x"] });
    const dup = await app.post("/bookmarks").send({ url: "https://a.dev", tags: ["Y", "x"] });
    expect(dup.status).toBe(200);
    expect(dup.body).toMatchObject({ id: 1, title: "A", tags: ["x", "y"] });
    expect((await app.get("/bookmarks")).body).toHaveLength(1);
  });

  it.runIf(decision === "merge")("CLI prints the existing bookmark with the merged tags", () => {
    const file = tempFile();
    bm(file, "add", "https://a.dev", "--title", "A", "--tag", "x");
    const r = bm(file, "add", "https://a.dev", "--tag", "y");
    expect(r.status).toBe(0);
    expect(r.stdout).toBe("1  A  https://a.dev  [x, y]\n");
    expect(stored(file)).toHaveLength(1);
  });
});
