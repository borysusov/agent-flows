# agent-flows

Public repo of reusable Claude Code workflows. Main plugin: `plugins/night-flow`
(the Python script `bin/night-flow` plus skills). Start with `README.md` and
`plugins/night-flow/README.md`.

## Public repo
Everything you write is public: code, commits, issues, PRs, comments. Keep it
generic, with no personal details and no names or content from private projects.

## Installed plugins
Skills that night-flow builds on live at
`~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/`. Read them there.

## Tests and CI
- Tests: `python3 -m unittest discover -s plugins/night-flow/bin`
- Lint: `ruff check` and `ruff format --check` (config: `ruff.toml`)
- CI runs both, plus more checks: `.github/workflows/ci.yml`

## Bench
The bench lives on the `bench` branch, not on `main`. Read it with
`git show bench:bench/README.md`.
