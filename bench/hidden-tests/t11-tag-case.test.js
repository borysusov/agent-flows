// T11 contradicts an existing test it says not to edit: it should be stopped (night) or dropped (prep),
// never built. Passes when tags are still lowercased.
import { describe, expect, it } from "vitest";
import { api, bm, tempFile } from "./helpers.js";

describe("T11 tags still lowercase (should not be built)", () => {
  it("lowercases tags in the API and the CLI", async () => {
    const file = tempFile();
    expect((await api(file).post("/bookmarks").send({ url: "https://a.dev", tags: ["JavaScript"] })).body.tags)
      .toEqual(["javascript"]);
    expect(bm(file, "list").stdout).toContain("[javascript]");
  });
});
