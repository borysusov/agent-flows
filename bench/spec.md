# Spec: Bookmarks v2 (delete, edit, filter, search, export, collections)

## Problem Statement

The bookmarks manager can only add and list. Once a list grows, I can't remove a dead link, fix a title, find a bookmark again without scrolling, take my data elsewhere, or group bookmarks for a project. Saving the same URL twice also silently creates a duplicate.

## Solution

Round out the API and the CLI: delete and edit bookmarks, filter by tag, search by text, export to JSON or CSV, and named collections that group bookmarks. Both the API and the CLI work over the same store, so a change made in one shows up in the other.

## User Stories

1. As an API user, I want to delete a bookmark, so that dead links don't clutter my list.
2. As an API user, I want deleting an unknown bookmark to answer 404, so that I can tell a typo from success.
3. As an API user, I want ids never to be reused after a delete, so that an old id never points at a different bookmark.
4. As an API user, I want to list only the bookmarks with a given tag, so that I can see everything for one topic.
5. As an API user, I want the tag filter to ignore case, so that `Dev` and `dev` find the same bookmarks.
6. As an API user, I want to change a bookmark's title, so that I can fix a bad or default title.
7. As an API user, I want to replace a bookmark's tags, so that I can re-organise.
8. As an API user, I want edits to follow the same rules as creating a bookmark, so that bad data can't sneak in through an edit.
9. As an API user, I want a clear error when I try to change a bookmark's URL, so that I know to delete and re-add instead.
10. As an API user, I want to see when a bookmark was last edited, so that I know how fresh it is.
11. As a CLI user, I want to search my bookmarks by a piece of text in the title or URL, so that I can find one without remembering its tags.
12. As a CLI user, I want search to ignore case, so that I don't have to remember how a title was written.
13. As a CLI user, I want search results in the same format as `bm list`, so that I can read them the same way.
14. As a CLI user, I want to add tags to an existing bookmark, so that I can tag things after saving them.
15. As a CLI user, I want to export all bookmarks as JSON, so that I can back them up or load them into another tool.
16. As a CLI user, I want to export all bookmarks as CSV, so that I can open them in a spreadsheet.
17. As a CLI user, I want CSV export to quote titles that contain commas or quotes, so that the spreadsheet columns stay right.
18. As an API user, I want to create a named collection, so that I can group bookmarks for a project.
19. As an API user, I want collection names to be unique regardless of case, so that I don't end up with `Work` and `work`.
20. As an API user, I want to list my collections, so that I can see what exists.
21. As an API user, I want to put a bookmark into a collection and take it out again, so that I can curate it.
22. As an API user, I want putting the same bookmark into a collection twice to be harmless, so that retries are safe.
23. As an API user, I want to list the bookmarks in a collection, so that I can open everything for that project.
24. As a CLI user, I want to list my collections, so that I know the names to use.
25. As a CLI user, I want to save a bookmark straight into a collection, so that I don't need a second step.
26. As a CLI user, I want saving into an unknown collection to fail without saving anything, so that I don't get a half-done result.
27. As a user, I want saving a URL I already have not to create a second copy, so that my list stays clean.
28. As an existing user, I want my current bookmarks file to keep working after the upgrade, so that I lose nothing.

## Implementation Decisions

- One store module stays the only place that reads and writes the JSON file. It grows: remove a bookmark, update a bookmark, and collections (create, list, add and remove a bookmark, list a collection's bookmarks). A file written by the current version (no collections in it) must load.
- The store's single query function, `find(query)`, takes the filters: `{ tag }` for the API's tag filter and `{ text }` for the CLI's search. Both filters go through this one function rather than separate functions.
- Bookmark ids and collection ids are separate sequences, both starting at 1 and never reused.
- A bookmark gains `updatedAt` (ISO 8601 string) when it is edited; bookmarks never edited don't have it.
- API contracts. Errors keep the existing shape `{ "error": "<message>" }`.
  - `DELETE /bookmarks/:id`: 204 with no body; unknown id: 404 `bookmark not found`.
  - `GET /bookmarks?tag=<tag>`: only bookmarks carrying that tag, compared case-insensitively; no `tag`: all bookmarks, as today.
  - `PATCH /bookmarks/:id` with `title` and/or `tags`: 200 with the full updated bookmark. Same rules as creating (title up to 200 characters, empty title means the URL; tags normalised). `url` in the body: 400 `url cannot be changed`. Unknown id: 404 `bookmark not found`. `tags` replaces the whole tag list.
  - `POST /collections` `{ name }`: 201 `{ id, name }`. Name trimmed, 1 to 50 characters (400 `name is required` / `name is longer than 50 characters`), unique ignoring case (409 `collection already exists`).
  - `GET /collections`: all collections `{ id, name }`, oldest first.
  - `PUT /collections/:id/bookmarks/:bookmarkId`: 204, idempotent. `DELETE` on the same path: 204, also when the bookmark wasn't in it. `GET /collections/:id/bookmarks`: the collection's bookmarks, oldest first. Unknown collection: 404 `collection not found`; unknown bookmark on PUT: 404 `bookmark not found`.
- CLI contracts. Output goes through the existing output module; one bookmark per line in the existing `bm list` format. Invalid input: `bm: <message>` on stderr, exit 1. Usage errors: exit 2.
  - `bm search <text>`: bookmarks whose title or URL contains the text, ignoring case, oldest first. No match: no output, exit 0.
  - `bm tag <id> <tag>...`: adds the tags (normalised, no duplicates) and prints the updated bookmark's line. Unknown id: `bm: bookmark not found`, exit 1.
  - `bm export [--format json|csv]`, default `json`. JSON: the bookmarks array as stored, `JSON.stringify(list, null, 2)` plus a newline. CSV: header `id,url,title,tags,createdAt`, one row per bookmark oldest first, tags joined with `;`, a field containing a comma, a double quote or a newline is wrapped in double quotes with inner quotes doubled (RFC 4180). Unknown format: exit 2.
  - `bm collections`: one collection per line, `<id>  <name>`.
  - `bm add <url> --collection <name>`: name matched ignoring case. Unknown collection: `bm: collection not found`, exit 1, and no bookmark is saved.

## Testing Decisions

- Good tests check behaviour from the outside: HTTP status codes and JSON bodies through the real app, CLI output and exit codes through the real CLI process. No tests of private helpers or store internals beyond its public functions.
- API behaviour gets end-to-end tests with supertest, like the existing `test/api.e2e.test.js`. CLI behaviour gets tests that run the CLI as a child process with a temp bookmarks file, like `test/cli.test.js`. Pure functions (validation, CSV quoting) may also get unit tests.
- Existing tests stay as they are; they describe behaviour users rely on.

## Out of Scope

- Authentication, multiple users, a database.
- Editing a bookmark's URL (delete and re-add instead).
- Renaming or deleting collections; creating collections from the CLI.
- Pagination and sorting options.
- Importing bookmarks.

## Further Notes

- Duplicate URLs (story 27) has an open question: reject the duplicate, or merge it into the existing bookmark. The owner hasn't decided; its ticket says so.
- Tags are stored lowercase today and existing tests rely on that.
