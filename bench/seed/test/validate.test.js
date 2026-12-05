import { describe, expect, it } from "vitest";
import { normaliseTags, validateTitle, validateUrl, ValidationError } from "../src/validate.js";

describe("validateUrl", () => {
  it("accepts http and https URLs", () => {
    expect(validateUrl("https://example.com/a")).toBe("https://example.com/a");
    expect(validateUrl("http://example.com")).toBe("http://example.com");
  });

  it("rejects missing, malformed and non-http URLs", () => {
    for (const bad of [undefined, "", "example.com", "ftp://example.com", "javascript:alert(1)"]) {
      expect(() => validateUrl(bad)).toThrow(ValidationError);
    }
  });
});

describe("normaliseTags", () => {
  it("lowercases, trims, drops empty tags and duplicates, keeps order", () => {
    expect(normaliseTags([" Dev", "js", "JS", "", "dev "])).toEqual(["dev", "js"]);
  });

  it("stores tags lowercase whatever case was typed", () => {
    expect(normaliseTags(["JavaScript", "TypeScript"])).toEqual(["javascript", "typescript"]);
  });

  it("rejects anything but a list of strings", () => {
    expect(() => normaliseTags("dev")).toThrow(ValidationError);
    expect(() => normaliseTags([1])).toThrow(ValidationError);
  });
});

describe("validateTitle", () => {
  it("defaults to the URL and limits length", () => {
    expect(validateTitle(undefined, "https://x.dev")).toBe("https://x.dev");
    expect(() => validateTitle("a".repeat(201), "https://x.dev")).toThrow(ValidationError);
  });
});
