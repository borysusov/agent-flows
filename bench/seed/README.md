# Bookmarks

A small bookmarks manager with a REST API and a CLI, used as a benchmark project for agent workflows. See `AGENTS.md`.

```bash
npm ci
npm test
BOOKMARKS_FILE=/tmp/bm.json node src/cli.js add https://example.com --tag demo
npm start   # API on :3000
```
