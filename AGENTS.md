# agent-flows

## Public repo

This repo is public. In code, commits, issues, PRs and comments, write generic content only: no real names, emails or home-folder paths, and nothing from private projects.

## Installed plugins

When a night-flow skill builds on another plugin's skill (for example Matt Pocock's), read that skill at `~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/`.

## Tests and lint

Code targets Python 3.9 with no packages. `.github/workflows/ci.yml` is the source of truth: it also gates coverage and checks JSON and workflow files. Install the `coverage` and `ruff` versions it pins, then from the repo root:

```bash
coverage run -m unittest discover -s plugins/night-flow/bin && coverage report
python3 -m unittest discover -s .github/scripts
ruff check && ruff format --check
python3 .github/scripts/check_limit.py plugins
```

## Bench

For anything about the bench (night-flow against another workflow on the same tickets), work on the `bench` branch; `main` doesn't have it. Start with `git show origin/bench:bench/README.md`.
