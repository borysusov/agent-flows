/**
 * Input rules shared by the API and the CLI.
 * A validation problem throws a ValidationError; callers turn it into a 400 or an exit code.
 */

/** Bad input from a user: shown to them as is. */
export class ValidationError extends Error {}

/**
 * Check a bookmark URL: only absolute http(s) URLs are allowed.
 * @param {unknown} url
 * @returns {string} the URL as given
 */
export function validateUrl(url) {
  if (typeof url !== "string" || url.trim() === "") throw new ValidationError("url is required");
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    throw new ValidationError(`not a valid URL: ${url}`);
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new ValidationError(`only http and https URLs are allowed: ${url}`);
  }
  return url;
}

/**
 * Normalise tags: trimmed, lowercased, empty ones dropped, duplicates removed, order kept.
 * @param {unknown} tags
 * @returns {string[]}
 */
export function normaliseTags(tags) {
  if (tags === undefined) return [];
  if (!Array.isArray(tags) || tags.some((t) => typeof t !== "string")) {
    throw new ValidationError("tags must be a list of strings");
  }
  return [...new Set(tags.map((t) => t.trim().toLowerCase()).filter(Boolean))];
}

/**
 * Check a title: optional, at most 200 characters. Defaults to the URL.
 * @param {unknown} title
 * @param {string} url
 * @returns {string}
 */
export function validateTitle(title, url) {
  if (title === undefined || title === "") return url;
  if (typeof title !== "string") throw new ValidationError("title must be a string");
  if (title.length > 200) throw new ValidationError("title is longer than 200 characters");
  return title;
}
