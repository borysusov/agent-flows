// Shared by the hidden tests. Copied with them into <checkout>/bench-hidden/, so ../src is the checkout's code.
import { spawnSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import request from "supertest";
import { createApp } from "../src/app.js";
import { createStore } from "../src/store.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;

export function tempFile() {
  return join(mkdtempSync(join(tmpdir(), "bm-hidden-")), "bookmarks.json");
}

/** A supertest agent over the real app, on a bookmarks file (a fresh one by default). */
export function api(file = tempFile()) {
  return request(createApp({ store: createStore({ file }) }));
}

/** Run the real CLI on a bookmarks file. */
export function bm(file, ...args) {
  return spawnSync("node", [CLI, ...args], { env: { ...process.env, BOOKMARKS_FILE: file }, encoding: "utf8" });
}

export function stored(file) {
  return createStore({ file }).find();
}
