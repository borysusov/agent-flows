# Bookmarks

A small bookmarks manager: a REST API (`src/app.js`, served by `src/server.js`) and a CLI (`bm`, `src/cli.js`), both over one store (`src/store.js`) saved to a JSON file (`BOOKMARKS_FILE`, default `bookmarks.json`).

## Commands

- `npm ci`: install.
- `npm test`: the whole test suite (vitest).

## Conventions

- Plain JavaScript, ES modules, Node 20+. No new dependencies without a ticket saying so.
- Input rules live in `src/validate.js` and throw `ValidationError`. The API answers 400 `{ "error": "<message>" }`; the CLI prints `bm: <message>` to stderr and exits 1. Usage errors exit 2.
- CLI output goes through `src/output.js` (`formatLine`, `print`, `printError`), so the line format lives in one place.
- Tests:
  - unit tests next to the module they test: `test/<module>.test.js`;
  - API end-to-end tests drive the real app through supertest: `test/*.e2e.test.js`;
  - CLI tests run the real CLI as a child process with a temp `BOOKMARKS_FILE`: `test/cli*.test.js`.
- Test behaviour from the outside (HTTP responses, CLI output and exit codes), not internals.

## Agent skills

### Issue tracker

Issues and specs live in this repo's GitHub Issues. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context. See `docs/agents/domain.md`.
