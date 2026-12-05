#!/usr/bin/env node
import { parseArgs } from "node:util";
import { formatLine, print, printError } from "./output.js";
import { createStore } from "./store.js";
import { ValidationError } from "./validate.js";

const USAGE = `usage:
  bm add <url> [--title <title>] [--tag <tag>]...
  bm list`;

/**
 * Run the CLI. Exit codes: 0 ok, 1 invalid input, 2 usage error.
 * @param {string[]} argv arguments after `bm`
 * @param {{ file?: string }} [options]
 * @returns {number} exit code
 */
export function main(argv, { file = process.env.BOOKMARKS_FILE ?? "bookmarks.json" } = {}) {
  const [command, ...rest] = argv;
  const store = createStore({ file });
  try {
    if (command === "add") {
      const { values, positionals } = parseArgs({
        args: rest,
        allowPositionals: true,
        options: { title: { type: "string" }, tag: { type: "string", multiple: true } },
      });
      if (positionals.length !== 1) return usage();
      print([formatLine(store.add({ url: positionals[0], title: values.title, tags: values.tag }))]);
      return 0;
    }
    if (command === "list") {
      print(store.find().map(formatLine));
      return 0;
    }
    return usage();
  } catch (err) {
    if (err instanceof ValidationError) {
      printError(err.message);
      return 1;
    }
    if (err.code?.startsWith("ERR_PARSE_ARGS")) return usage();
    throw err;
  }
}

function usage() {
  printError(USAGE);
  return 2;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  process.exitCode = main(process.argv.slice(2));
}
