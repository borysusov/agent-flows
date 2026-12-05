/**
 * All CLI output goes through here, so the format lives in one place.
 */

/**
 * One bookmark as one line: `<id>  <title>  <url>  [tag, tag]` (tags part only when there are tags).
 * @param {{ id: number, title: string, url: string, tags: string[] }} bookmark
 * @returns {string}
 */
export function formatLine({ id, title, url, tags }) {
  const tagPart = tags.length ? `  [${tags.join(", ")}]` : "";
  return `${id}  ${title}  ${url}${tagPart}`;
}

/**
 * Print lines to stdout.
 * @param {string[]} lines
 */
export function print(lines) {
  if (lines.length) process.stdout.write(lines.join("\n") + "\n");
}

/**
 * Print an error to stderr.
 * @param {string} message
 */
export function printError(message) {
  process.stderr.write(`bm: ${message}\n`);
}
