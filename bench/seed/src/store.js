import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { normaliseTags, validateTitle, validateUrl } from "./validate.js";

/**
 * The bookmarks store: an in-memory list, saved to a JSON file after every change.
 * Without a file it is memory only (tests).
 *
 * A bookmark: { id: number, url: string, title: string, tags: string[], createdAt: string }
 *
 * @param {{ file?: string }} [options]
 */
export function createStore({ file } = {}) {
  const data = file && existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) : { nextId: 1, bookmarks: [] };

  function save() {
    if (file) writeFileSync(file, JSON.stringify(data, null, 2));
  }

  return {
    /**
     * Add a bookmark.
     * @param {{ url: unknown, title?: unknown, tags?: unknown }} input
     * @returns {object} the new bookmark
     */
    add({ url, title, tags }) {
      const bookmark = {
        id: data.nextId++,
        url: validateUrl(url),
        title: validateTitle(title, url),
        tags: normaliseTags(tags),
        createdAt: new Date().toISOString(),
      };
      data.bookmarks.push(bookmark);
      save();
      return bookmark;
    },

    /**
     * Get one bookmark by id.
     * @param {number} id
     * @returns {object | undefined}
     */
    get(id) {
      return data.bookmarks.find((b) => b.id === id);
    },

    /**
     * Find bookmarks, oldest first. Every bookmark today; filters go in `query`.
     * @param {object} [query]
     * @returns {object[]}
     */
    find(query = {}) {
      return data.bookmarks.slice();
    },
  };
}
